#[PURPOSE] Render every WRaDS page and collect the user inputs for account, order, report, and administration workflows.
#[SECTION] Standard-library imports for timestamps and price calculations.
from collections.abc import Callable
from datetime import datetime
import math
import sqlite3

import folium
import pandas as pd
import streamlit as st
from streamlit_js_eval import get_geolocation
from streamlit_folium import st_folium

from delivery_location import (
    FALLBACK_LAT,
    FALLBACK_LNG,
    RouteResult,
    STORE_LAT,
    STORE_LNG,
    calculate_delivery_fee,
    format_route_duration,
    get_osrm_route,
    validate_coordinates,
)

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


#[CONFIRMATION] Queue consequential actions and show a modal with explicit Yes / No choices.
def request_confirmation(message: str, action: Callable[[], tuple[str, str]]) -> None:
    st.session_state["pending_confirmation"] = {
        "message": message,
        "action": action,
    }
    st.rerun()


@st.dialog(
    "Confirm this action",
    dismissible=False,
    icon=":material/warning:",
)
def _confirmation_dialog() -> None:
    pending = st.session_state.get("pending_confirmation")
    if pending is None:
        st.rerun()
    st.warning(pending["message"])
    with st.container(horizontal=True, horizontal_alignment="right"):
        if st.button("Yes", type="primary", key="confirmation_yes"):
            st.session_state.pop("pending_confirmation", None)
            kind, message = pending["action"]()
            st.session_state["action_notice"] = {
                "kind": kind,
                "message": message,
            }
            st.rerun()
        if st.button("No", key="confirmation_no"):
            st.session_state.pop("pending_confirmation", None)
            st.rerun()


def show_confirmation_dialog() -> None:
    if "pending_confirmation" in st.session_state:
        _confirmation_dialog()


def show_action_notice() -> None:
    notice = st.session_state.pop("action_notice", None)
    if notice is None:
        return
    if notice["kind"] == "success":
        st.success(notice["message"])
    elif notice["kind"] == "error":
        st.error(notice["message"])
    elif notice["kind"] == "warning":
        st.warning(notice["message"])
    else:
        st.info(notice["message"])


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


def _delivery_location_controls() -> tuple[float, float]:
    st.session_state.setdefault(
        "customer_lat",
        st.session_state.get("delivery_location_lat", FALLBACK_LAT),
    )
    st.session_state.setdefault(
        "customer_lng",
        st.session_state.get("delivery_location_lng", FALLBACK_LNG),
    )
    st.session_state.setdefault("delivery_location_source", "fallback")
    st.session_state.setdefault("delivery_geo_attempt", 0)
    st.session_state.setdefault("delivery_geo_handled_attempt", -1)
    st.session_state.setdefault("delivery_geo_should_apply", True)
    st.session_state.setdefault("delivery_geo_message", None)
    st.session_state.setdefault("delivery_location_input_version", 0)
    st.session_state.setdefault("delivery_map_key_version", 0)

    geo_attempt = int(st.session_state["delivery_geo_attempt"])
    geolocation = get_geolocation(component_key=f"delivery_geolocation_{geo_attempt}")
    if (
        geolocation is not None
        and st.session_state["delivery_geo_handled_attempt"] != geo_attempt
    ):
        st.session_state["delivery_geo_handled_attempt"] = geo_attempt
        if isinstance(geolocation, dict) and "error" in geolocation:
            error = geolocation["error"]
            detail = (
                error.get("message", "The browser could not determine your location.")
                if isinstance(error, dict)
                else "The browser could not determine your location."
            )
            st.session_state["delivery_geo_message"] = (
                "Automatic location detection was unavailable. "
                f"Using the current or default location instead. {detail}"
            )
            st.session_state["delivery_geo_should_apply"] = False
        elif isinstance(geolocation, dict):
            coords = geolocation.get("coords")
            try:
                if not isinstance(coords, dict):
                    raise ValueError("The browser returned incomplete coordinates.")
                latitude, longitude = validate_coordinates(
                    coords.get("latitude"),
                    coords.get("longitude"),
                )
            except (TypeError, ValueError):
                st.session_state["delivery_geo_message"] = (
                    "Automatic location detection returned invalid coordinates. "
                    "Use the map or enter coordinates manually."
                )
                st.session_state["delivery_geo_should_apply"] = False
            else:
                if st.session_state["delivery_geo_should_apply"]:
                    st.session_state["customer_lat"] = latitude
                    st.session_state["customer_lng"] = longitude
                    st.session_state["delivery_location_source"] = "device"
                    st.session_state["delivery_location_input_version"] += 1
                    st.session_state["delivery_map_key_version"] += 1
                    st.session_state["delivery_geo_message"] = None
                    st.session_state["delivery_geo_should_apply"] = False
        else:
            st.session_state["delivery_geo_message"] = (
                "Automatic location detection returned an unexpected response. "
                "Use the map or enter coordinates manually."
            )
            st.session_state["delivery_geo_should_apply"] = False

    st.subheader("Choose delivery location")
    st.caption(
        "Your browser may ask permission to detect your location. Coordinates are "
        "used to calculate the route and are not saved with the order."
    )
    if st.session_state["delivery_geo_message"]:
        st.warning(st.session_state["delivery_geo_message"])
    elif (
        st.session_state["delivery_location_source"] == "fallback"
        and st.session_state["delivery_geo_should_apply"]
        and geolocation is None
    ):
        st.info("Detecting your location. You can still adjust it manually.")

    if st.button("Re-detect My Location", key="redetect_delivery_location"):
        st.session_state["delivery_geo_attempt"] = geo_attempt + 1
        st.session_state["delivery_geo_handled_attempt"] = -1
        st.session_state["delivery_geo_should_apply"] = True
        st.session_state["delivery_geo_message"] = None
        st.rerun()

    input_version = int(st.session_state["delivery_location_input_version"])
    with st.form(f"manual_delivery_location_{input_version}"):
        latitude = st.number_input(
            "Customer latitude",
            min_value=-90.0,
            max_value=90.0,
            value=float(st.session_state["customer_lat"]),
            step=0.0001,
            format="%.6f",
            key=f"manual_delivery_lat_{input_version}",
        )
        longitude = st.number_input(
            "Customer longitude",
            min_value=-180.0,
            max_value=180.0,
            value=float(st.session_state["customer_lng"]),
            step=0.0001,
            format="%.6f",
            key=f"manual_delivery_lng_{input_version}",
        )
        coordinates_submitted = st.form_submit_button("Apply coordinates")
    if coordinates_submitted:
        try:
            latitude, longitude = validate_coordinates(latitude, longitude)
        except ValueError as error:
            st.error(str(error))
        else:
            st.session_state["customer_lat"] = latitude
            st.session_state["customer_lng"] = longitude
            st.session_state["delivery_location_source"] = "manual"
            st.session_state["delivery_geo_should_apply"] = False
            st.session_state["delivery_geo_handled_attempt"] = geo_attempt
            st.session_state["delivery_location_input_version"] += 1
            st.session_state["delivery_map_key_version"] += 1
            st.rerun()

    return (
        float(st.session_state["customer_lat"]),
        float(st.session_state["customer_lng"]),
    )


def _render_delivery_map(
    customer_lat: float,
    customer_lng: float,
    route_result: RouteResult,
) -> None:
    st.session_state.setdefault("delivery_map_key_version", 0)
    st.session_state.setdefault("delivery_location_input_version", 0)
    st.session_state.setdefault("delivery_location_source", "fallback")
    st.session_state.setdefault("delivery_geo_should_apply", True)
    st.caption(
        "Click anywhere on the map to move your location pin if automatic detection "
        "is inaccurate."
    )
    delivery_map = folium.Map(
        location=(customer_lat, customer_lng),
        zoom_start=14,
        control_scale=True,
    )
    folium.Marker(
        (STORE_LAT, STORE_LNG),
        tooltip="WRaDS store",
        popup="Store / destination",
        icon=folium.Icon(color="green", icon="home", prefix="fa"),
    ).add_to(delivery_map)
    folium.Marker(
        (customer_lat, customer_lng),
        tooltip="Customer location",
        popup="Delivery location",
        icon=folium.Icon(color="red", icon="user", prefix="fa"),
    ).add_to(delivery_map)
    if (
        route_result.ok
        and not route_result.is_estimate
        and route_result.route_coordinates
    ):
        folium.PolyLine(
            route_result.route_coordinates,
            color="#1769aa",
            weight=5,
            opacity=0.9,
            tooltip="Driving route",
        ).add_to(delivery_map)
    if (customer_lat, customer_lng) != (STORE_LAT, STORE_LNG):
        delivery_map.fit_bounds(
            [(STORE_LAT, STORE_LNG), (customer_lat, customer_lng)],
            max_zoom=14,
        )

    map_data = st_folium(
        delivery_map,
        returned_objects=["last_clicked"],
        use_container_width=True,
        height=480,
        key=f"delivery_location_map_{st.session_state['delivery_map_key_version']}",
    )
    last_clicked = map_data.get("last_clicked") if isinstance(map_data, dict) else None
    if not isinstance(last_clicked, dict):
        return
    try:
        latitude, longitude = validate_coordinates(
            last_clicked.get("lat"),
            last_clicked.get("lng"),
        )
    except (TypeError, ValueError):
        st.warning("The map returned invalid coordinates. Please choose another spot.")
        return

    if (
        abs(latitude - customer_lat) > 1e-7
        or abs(longitude - customer_lng) > 1e-7
    ):
        st.session_state["customer_lat"] = latitude
        st.session_state["customer_lng"] = longitude
        st.session_state["delivery_location_source"] = "map"
        st.session_state["delivery_geo_should_apply"] = False
        st.session_state["delivery_location_input_version"] += 1
        st.session_state["delivery_map_key_version"] += 1
        st.rerun()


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
    route_result: RouteResult | None = None
    if fulfillment == "Delivery":
        customer_lat, customer_lng = _delivery_location_controls()
        with st.spinner("Calculating the road route..."):
            route_result = get_osrm_route(
                STORE_LAT,
                STORE_LNG,
                customer_lat,
                customer_lng,
            )
        if route_result is not None and route_result.ok:
            delivery_distance_m = math.ceil(route_result.distance_m)
            distance_label = (
                f"{route_result.distance_m:,.1f} m"
                + (
                    f" ({route_result.distance_m / 1000:.2f} km)"
                    if route_result.distance_m >= 1000
                    else ""
                )
            )
            distance_col, duration_col = st.columns(2)
            distance_col.metric(
                "Estimated straight-line distance"
                if route_result.is_estimate
                else "Road distance to the store",
                distance_label,
            )
            duration_col.metric(
                "Estimated driving time",
                format_route_duration(route_result.duration_seconds),
            )
            if route_result.is_estimate:
                st.info(
                    "OSRM is unavailable, so this is a straight-line estimate. "
                    "Delivery pricing is disabled until a road route is available."
                )
        elif route_result is not None:
            st.error(route_result.error or "Could not calculate the delivery route.")

        _render_delivery_map(customer_lat, customer_lng, route_result)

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
    delivery_amount: int | None = 0
    if fulfillment == "Delivery":
        if (
            route_result is not None
            and route_result.ok
            and not route_result.is_estimate
        ):
            delivery_amount = calculate_delivery_fee(route_result.distance_m)
        else:
            delivery_amount = None
    amount = water_amount + container_amount + (delivery_amount or 0)
    peso_effect = (
        int(containers_borrowed) - int(containers_returned)
    ) * CONTAINER_DEPOSIT
    final_payable = amount + peso_effect

    #[DISPLAY] Avoid pricing delivery orders when only an estimated distance is available.
    st.subheader("Estimated total")
    amount_col, deposit_col, payable_col = st.columns(3)
    amount_col.metric(
        "Order amount",
        (
            f"₱{amount:,.2f}"
            if delivery_amount is not None
            else "Unavailable"
        ),
    )
    deposit_col.metric("Container deposit / credit", f"₱{peso_effect:,.2f}")
    payable_col.metric(
        "Final payable",
        f"₱{final_payable:,.2f}" if delivery_amount is not None else "Unavailable",
    )

    #[SUBMIT] Ask for confirmation before saving the order.
    if st.button(
        "Place order",
        type="primary",
        disabled=delivery_amount is None,
    ):
        def place_order() -> tuple[str, str]:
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
                return "error", str(error)
            return "success", "Order placed and added to pending orders."

        request_confirmation(
            f"Place this order for {customer_name} with an estimated total of "
            f"₱{final_payable:,.2f}?",
            place_order,
        )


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

    #[AUTHORIZATION] Staff can update only orders linked to a Customer account.
    status_orders = pending
    if user["role"] == "Staff":
        status_orders = pending[pending["customer_user_id"].notna()]

    #[ADMINISTRATION] Staff and admins may move eligible active orders to another status.
    if user["role"] in {"Staff", "Admin"} and not status_orders.empty:
        st.subheader("Update order status")
        with st.form("update_order_status_form"):
            order_id = st.selectbox(
                "Order number",
                status_orders["id"].astype(int).tolist(),
                format_func=lambda value: (
                    f"#{value} — "
                    f"{status_orders.loc[status_orders['id'] == value, 'customer_name'].iloc[0]}"
                ),
            )
            status = st.selectbox(
                "New status",
                ["Pending", "Out for Delivery", "Delivered", "Cancelled"],
            )
            submitted = st.form_submit_button("Update order")
        if submitted:
            old_status = str(
                pending.loc[pending["id"] == order_id, "status"].iloc[0]
            )

            def update_status() -> tuple[str, str]:
                try:
                    updated = update_record_status(user_id, int(order_id), status)
                except (PermissionError, ValueError) as error:
                    return "error", str(error)
                if updated:
                    return "success", "Order status updated."
                return "warning", "That order has already changed. Refresh and try again."

            request_confirmation(
                f"Change order #{order_id} from {old_status} to {status}?",
                update_status,
            )
    elif user["role"] == "Staff":
        st.info("There are no active orders linked to customer accounts to update.")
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
                def cancel_order() -> tuple[str, str]:
                    try:
                        updated = update_record_status(
                            user_id, int(order_id), "Cancelled"
                        )
                    except (PermissionError, ValueError) as error:
                        return "error", str(error)
                    if updated:
                        return "success", "Order cancelled."
                    return "warning", "Only your pending orders can be cancelled."

                request_confirmation(
                    f"Cancel pending order #{order_id}?",
                    cancel_order,
                )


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
    st.subheader("Frequently asked questions")
    with st.expander("Why does WRaDS ask for my location?"):
        st.write(
            "For delivery orders, your browser location is used to calculate a "
            "driving route and delivery fee to the WRaDS store. You can deny "
            "permission and enter coordinates manually."
        )
    with st.expander("How do I correct an inaccurate location?"):
        st.write(
            "Click the map to move the customer pin. You can also enter latitude "
            "and longitude and select **Apply coordinates**."
        )
    with st.expander("What if the map or route cannot be loaded?"):
        st.write(
            "Check your internet connection. If OSRM routing is unavailable, WRaDS "
            "shows a straight-line estimate but blocks delivery orders until a road "
            "route is available. Pickup orders remain available, and you can still "
            "enter coordinates manually."
        )
    with st.expander("Are my exact coordinates saved with the order?"):
        st.write(
            "No. WRaDS uses your selected location to calculate the route, but saves "
            "the road distance in meters rather than your exact coordinates."
        )
    with st.expander("Which orders can Staff update?"):
        st.write(
            "Staff can change the status of active orders linked to a Customer "
            "account. Admins can also manage historical and unassigned records."
        )


#[AUTHORIZATION] Resolve the current user through the shared database helper.
def _current_user(user_id: int) -> dict | None:
    return get_user_by_id(user_id)


#[SESSION] Remove the signed-in user and rerun to return the app to authentication.
def logout_page() -> None:
    def logout() -> tuple[str, str]:
        st.session_state.pop("user_id", None)
        return "success", "You have been logged out."

    st.title("Log out", icon=":material/logout:")
    st.warning("Confirm that you want to end your WRaDS session.")
    if st.button("Log out", type="primary"):
        request_confirmation("Log out of WRaDS?", logout)
