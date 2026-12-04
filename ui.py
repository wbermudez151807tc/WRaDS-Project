#[PURPOSE] Render every WRaDS page and collect the user inputs for account, order, report, and administration workflows.
#[SECTION] Standard-library imports for timestamps and price calculations.
from datetime import datetime
import math
import sqlite3

import pandas as pd
import streamlit as st

#[SECTION] Database operations shared by the Streamlit page functions.
from db import (
    create_privileged_user,
    delete_record_admin,
    delete_user_account,
    get_user_by_id,
    list_customers,
    list_records_admin,
    list_users,
    load_records_for_user,
    save_record,
    update_record_status,
    update_record_admin,
    update_user_details,
)

#[CONFIG] Centralize water prices, container fees, and statuses used across multiple pages.
WATER_PRICES = {"Purified": 20, "Mineral": 25, "Alkaline": 35}
NEW_CONTAINER_PRICE = 125
CONTAINER_DEPOSIT = 125
ACTIVE_ORDER_STATUSES = {"Pending", "Out for Delivery"}


#[DISPLAY] Format and display a role-scoped order table with customer-visible payable totals.
def _show_records(records: pd.DataFrame) -> None:
    #[EMPTY] Stop rendering this table with a helpful message when no records exist.
    if records.empty:
        st.info("There are no orders to show yet.")
        return
    #[CALCULATION] Combine water/container charges with deposit or credit adjustments.
    displayed = records.copy()
    displayed["final_payable"] = (
        displayed["amount"].fillna(0) + displayed["peso_effect"].fillna(0)
    )
    #[TABLE] Limit columns and add readable names and numeric formats for the dataframe.
    columns = [
        "id",
        "customer_name",
        "order_type",
        "fulfillment",
        "water_type",
        "gallons",
        "status",
        "created_at",
        "final_payable",
    ]
    st.dataframe(
        displayed[columns],
        width="stretch",
        hide_index=True,
        column_config={
            "id": st.column_config.NumberColumn("Order #", format="%d"),
            "customer_name": "Customer",
            "order_type": "Order type",
            "fulfillment": "Fulfillment",
            "water_type": "Water",
            "gallons": st.column_config.NumberColumn("Gallons", format="%d"),
            "status": "Status",
            "created_at": "Created",
            "final_payable": st.column_config.NumberColumn(
                "Final payable", format="₱%.2f"
            ),
        },
    )


#[DATA] Load role-scoped orders for the active session user.
def _load_orders(user_id: int) -> pd.DataFrame:
    return load_records_for_user(user_id)


#[PAGE] Render account metrics and a short list of recent orders.
def dashboard_page() -> None:
    #[AUTHORIZATION] Resolve the signed-in user and stop when the session is invalid.
    user_id = st.session_state["user_id"]
    user = _current_user(user_id)
    if user is None:
        st.stop()
    records = _load_orders(user_id)
    #[UI] Display the welcome heading and overview metrics.
    st.title("Dashboard", icon=":material/dashboard:")
    st.caption(f"Welcome, {user['name']}. Here is your order overview.")

    pending_count = int(records["status"].isin(ACTIVE_ORDER_STATUSES).sum())
    completed_count = int((records["status"] == "Delivered").sum())
    total_spent = float(
        (
            records.loc[records["status"] == "Delivered", "amount"].fillna(0)
            + records.loc[records["status"] == "Delivered", "peso_effect"].fillna(0)
        ).sum()
    )
    first, second, third = st.columns(3)
    first.metric("Total orders", len(records), border=True)
    second.metric("Open orders", pending_count, border=True)
    if user["role"] == "Customer":
        third.metric("Delivered", completed_count, border=True)
        st.metric("Total paid", f"₱{total_spent:,.2f}")
    else:
        third.metric("Delivered", completed_count, border=True)

    st.subheader("Recent orders")
    _show_records(records.head(5))


#[PAGE] Render order inputs, calculate the estimate, and submit a pending order.
def create_order_page() -> None:
    #[AUTHORIZATION] Resolve the active user and stop if the session is no longer valid.
    user_id = st.session_state["user_id"]
    user = _current_user(user_id)
    if user is None:
        st.stop()
    st.title("Create order", icon=":material/add_shopping_cart:")
    st.caption("Review the estimate before submitting. New orders start as pending.")

    #[INPUT] Customers are fixed to themselves; staff and admins may select an active customer.
    if user["role"] == "Customer":
        customer_id = user_id
        customer_name = user["name"]
        st.text_input("Customer", value=customer_name, disabled=True)
    else:
        customers = list_customers(user_id).to_dict(orient="records")
        if not customers:
            st.info("Create a customer account before placing an order for them.")
            st.stop()
        customer = st.selectbox(
            "Customer account",
            customers,
            format_func=lambda item: f"{item['name']} ({item['email']})",
        )
        customer_id = int(customer["id"])
        customer_name = str(customer["name"])

    #[INPUT] Collect order type, fulfillment, water, quantity, and container information.
    order_type = st.selectbox("Order type", ["Refill", "New Container"])
    fulfillment = st.selectbox("Fulfillment", ["Pickup / Walk-in", "Delivery"])
    water_type = st.selectbox("Water type", list(WATER_PRICES))
    gallons = st.number_input("Gallons / jugs", min_value=1, step=1)

    delivery_distance_m = 0
    if fulfillment == "Delivery":
        delivery_distance_m = st.number_input(
            "Delivery distance in meters", min_value=0, step=100
        )

    borrowed_col, returned_col = st.columns(2)
    with borrowed_col:
        containers_borrowed = st.number_input(
            "Containers borrowed", min_value=0, step=1
        )
    with returned_col:
        containers_returned = st.number_input(
            "Containers returned", min_value=0, step=1
        )

    #[CALCULATION] Compute water, container, delivery, deposit, and final payable amounts.
    water_amount = int(gallons) * WATER_PRICES[water_type]
    container_amount = (
        int(gallons) * NEW_CONTAINER_PRICE if order_type == "New Container" else 0
    )
    delivery_amount = (
        math.ceil((delivery_distance_m - 249) / 250) * 10
        if fulfillment == "Delivery" and delivery_distance_m > 0
        else 0
    )
    amount = water_amount + container_amount + delivery_amount
    peso_effect = (
        int(containers_borrowed) - int(containers_returned)
    ) * CONTAINER_DEPOSIT
    final_payable = amount + peso_effect

    #[DISPLAY] Present the calculated components as a three-column estimate.
    st.subheader("Estimated total")
    amount_col, deposit_col, payable_col = st.columns(3)
    amount_col.metric("Order amount", f"₱{amount:,.2f}")
    deposit_col.metric("Container deposit / credit", f"₱{peso_effect:,.2f}")
    payable_col.metric("Final payable", f"₱{final_payable:,.2f}")

    #[SUBMIT] Save the order and surface database or authorization errors.
    if st.button("Place order", type="primary"):
        try:
            save_record(
                actor_id=user_id,
                customer_user_id=customer_id,
                customer_name=customer_name,
                order_type=order_type,
                fulfillment=fulfillment,
                water_type=water_type,
                gallons=int(gallons),
                delivery_distance_m=int(delivery_distance_m),
                containers_borrowed=int(containers_borrowed),
                containers_returned=int(containers_returned),
                amount=float(amount),
                peso_effect=float(peso_effect),
                created_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            )
        except (PermissionError, ValueError, sqlite3.IntegrityError) as error:
            st.error(str(error))
        else:
            st.success("Order placed and added to pending orders.")


#[PAGE] Show active orders and provide status or cancellation controls by role.
def pending_orders_page() -> None:
    user_id = st.session_state["user_id"]
    user = _current_user(user_id)
    if user is None:
        st.stop()
    st.title("Pending orders", icon=":material/pending_actions:")
    records = _load_orders(user_id)
    pending = records[records["status"].isin(ACTIVE_ORDER_STATUSES)]
    _show_records(pending)
    if pending.empty:
        return

    #[ADMINISTRATION] Staff and admins may move an active order to another valid status.
    if user["role"] in {"Staff", "Admin"}:
        st.subheader("Update order status")
        with st.form("update_order_status_form"):
            order_id = st.selectbox(
                "Order number",
                pending["id"].astype(int).tolist(),
                format_func=lambda value: (
                    f"#{value} — "
                    f"{pending.loc[pending['id'] == value, 'customer_name'].iloc[0]}"
                ),
            )
            status = st.selectbox(
                "New status",
                ["Pending", "Out for Delivery", "Delivered", "Cancelled"],
            )
            submitted = st.form_submit_button("Update order")
        if submitted:
            try:
                updated = update_record_status(user_id, int(order_id), status)
            except (PermissionError, ValueError) as error:
                st.error(str(error))
            else:
                if updated:
                    st.success("Order status updated.")
                    st.rerun()
                else:
                    st.warning("That order has already changed. Refresh and try again.")
    #[CANCEL] Customers may cancel only their own pending orders.
    elif user["role"] == "Customer":
        cancellable = pending[pending["status"] == "Pending"]
        if not cancellable.empty:
            st.subheader("Cancel a pending order")
            with st.form("cancel_order_form"):
                order_id = st.selectbox(
                    "Order number",
                    cancellable["id"].astype(int).tolist(),
                    key="cancel_order_id",
                )
                submitted = st.form_submit_button("Cancel order")
            if submitted:
                updated = update_record_status(user_id, int(order_id), "Cancelled")
                if updated:
                    st.success("Order cancelled.")
                    st.rerun()
                else:
                    st.warning("Only your pending orders can be cancelled.")


#[PAGE] Display order history, excluding pending and out-for-delivery statuses.
def history_page() -> None:
    user_id = st.session_state["user_id"]
    if _current_user(user_id) is None:
        st.stop()
    st.title("Order history", icon=":material/history:")
    records = _load_orders(user_id)
    history = records[~records["status"].isin(ACTIVE_ORDER_STATUSES)]
    _show_records(history)


#[PAGE] Restrict account and order administration to active administrators.
def manage_users_page() -> None:
    user_id = st.session_state["user_id"]
    user = _current_user(user_id)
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
    #[ROUTE] Switch the management page between account and order administration.
    if area == "Orders":
        _manage_order_records(user_id)
    else:
        _manage_user_accounts(user_id)


#[ADMINISTRATION] Edit, delete, provision, and list customer or privileged accounts.
def _manage_user_accounts(user_id: int) -> None:
    #[NOTIFICATION] Consume and display one-time account-management feedback after reruns.
    notice = st.session_state.pop("account_management_notice", None)
    if notice:
        if notice["kind"] == "error":
            st.error(notice["message"])
        else:
            st.success(notice["message"])

    users = list_users(user_id)
    #[EDIT] Build an account selector and password epoch to reset form fields after saves.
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
        #[FORM] Collect editable account fields and an optional replacement password.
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

        #[SUBMIT] Match password confirmation and call the account update operation.
        if save_submitted:
            if new_password != confirmation:
                notice = {"kind": "error", "message": "The passwords do not match."}
            else:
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
                    notice = {
                        "kind": "error",
                        "message": "An account with that email already exists.",
                    }
                except (PermissionError, ValueError) as error:
                    notice = {"kind": "error", "message": str(error)}
                else:
                    notice = {"kind": "success", "message": "Account changes saved."}
            st.session_state["account_management_notice"] = notice
            st.session_state["account_password_epoch"] = password_epoch + 1
            st.rerun()

        #[DELETE] Protect the signed-in administrator, but allow deleting other accounts.
        if int(target_id) == user_id:
            st.warning("You cannot delete your own administrator account.")
        else:
            linked_orders = int(target["linked_orders"])
            st.subheader("Delete account")
            st.warning(
                f"This permanently deletes the account and all {linked_orders} linked "
                "orders. This cannot be undone."
            )
            with st.form(f"delete_account_{target_id}"):
                confirmed = st.checkbox(
                    f"Confirm deleting {target['email']} and its linked orders"
                )
                delete_submitted = st.form_submit_button(
                    "Delete account and linked orders"
                )
            if delete_submitted:
                if not confirmed:
                    st.error("Confirm the deletion before continuing.")
                else:
                    try:
                        deleted_orders = delete_user_account(user_id, int(target_id))
                    except (PermissionError, ValueError) as error:
                        st.error(str(error))
                    else:
                        st.session_state["account_management_notice"] = {
                            "kind": "success",
                            "message": (
                                f"Account deleted with {deleted_orders} linked orders."
                            ),
                        }
                        st.rerun()

    #[PROVISION] Present a form for creating Staff or Admin accounts.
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
    #[SUBMIT] Validate password confirmation and persist the privileged account.
    if submitted:
        if password != confirmation:
            st.error("The passwords do not match.")
        else:
            try:
                create_privileged_user(user_id, name, email, password, role)
            except (PermissionError, ValueError, sqlite3.IntegrityError) as error:
                message = (
                    "An account with that email already exists."
                    if isinstance(error, sqlite3.IntegrityError)
                    else str(error)
                )
                st.error(message)
            else:
                st.success(f"{role} account created.")
                st.rerun()

    #[DISPLAY] Show account details in a read-only table.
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


#[ADMINISTRATION] Edit or delete order records and manage their linked customer accounts.
def _manage_order_records(user_id: int) -> None:
    #[DATA] Load all order records and stop when there is nothing to manage.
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
            st.error(str(error))
        else:
            st.success("Order changes saved.")
            st.rerun()

    st.subheader("Delete an order")
    with st.form(f"delete_order_{record_id}"):
        confirmed = st.checkbox(
            f"Confirm permanently deleting order #{record_id}"
        )
        delete_submitted = st.form_submit_button("Delete order")
    if delete_submitted:
        if not confirmed:
            st.error("Confirm the deletion before continuing.")
        elif delete_record_admin(user_id, int(record_id)):
            st.success(f"Order #{record_id} deleted.")
            st.rerun()
        else:
            st.warning("That order no longer exists.")


#[PAGE] Restrict reports to administrators and summarize delivered order activity.
def reports_page() -> None:
    user_id = st.session_state["user_id"]
    user = _current_user(user_id)
    if user is None or user["role"] != "Admin":
        st.error("This page is available to administrators only.")
        st.stop()
    records = _load_orders(user_id)
    st.title("Reports", icon=":material/assessment:")
    st.caption("Order activity across all customers.")
    if records.empty:
        st.info("Reports will appear after the first order is placed.")
        return
    counts = (
        records.groupby("status", dropna=False)
        .size()
        .rename("Orders")
        .sort_values(ascending=False)
    )
    #[CALCULATION] Count orders by status and calculate revenue from delivered orders.
    chart_data = counts.rename_axis("Status").reset_index()
    st.bar_chart(
        chart_data,
        x="Status",
        y="Orders",
        alt="Number of orders by status",
    )
    delivered = records[records["status"] == "Delivered"]
    sales = float(
        (delivered["amount"].fillna(0) + delivered["peso_effect"].fillna(0)).sum()
    )
    st.metric("Delivered order total", f"₱{sales:,.2f}")


#[PAGE] Explain WRaDS, water prices, container deposits, and delivery pricing.
def about_page() -> None:
    user = _current_user(st.session_state["user_id"])
    if user is None:
        st.stop()
    st.title("About WRaDS", icon=":material/info:")
    st.write(
        "WRaDS helps customers place water-refill and container orders, "
        "while staff coordinate fulfillment and administrators manage access "
        "and review activity."
    )
    st.subheader("Water prices")
    st.dataframe(
        pd.DataFrame(
            {"Water type": list(WATER_PRICES), "Price per gallon": list(WATER_PRICES.values())}
        ),
        width="stretch",
        hide_index=True,
        column_config={
            "Price per gallon": st.column_config.NumberColumn(
                "Price per gallon", format="₱%.2f"
            )
        },
    )
    st.caption(
        "New containers are ₱125 each. Container deposits or credits are "
        "calculated at ₱125 per container. Delivery is ₱10 per 250 meters."
    )


#[AUTHORIZATION] Resolve the current user through the shared database helper.
def _current_user(user_id: int) -> dict | None:
    return get_user_by_id(user_id)


#[SESSION] Remove the signed-in user and rerun to return the app to authentication.
def logout_page() -> None:
    st.session_state.pop("user_id", None)
    st.rerun()
