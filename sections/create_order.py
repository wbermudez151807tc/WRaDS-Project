"""Create-order page and delivery-location controls."""

from datetime import datetime
import math
import sqlite3

import folium
import streamlit as st
from streamlit_folium import st_folium
from streamlit_js_eval import get_geolocation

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
from shared.constants import CONTAINER_DEPOSIT, NEW_CONTAINER_PRICE, WATER_PRICES
from shared.database import list_customers, save_record
from shared.ui_helpers import current_user, request_confirmation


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


def create_order_page() -> None:
    user_id = st.session_state["user_id"]
    user = current_user(user_id)
    if user is None:
        st.stop()
    st.title("Create order", icon=":material/add_shopping_cart:")
    st.caption("Review the estimate before submitting. New orders start as pending.")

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
        if route_result.ok:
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
        else:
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

    water_amount = int(gallons) * WATER_PRICES[water_type]
    container_amount = (
        int(gallons) * NEW_CONTAINER_PRICE if order_type == "New Container" else 0
    )
    delivery_amount: int | None = 0
    if fulfillment == "Delivery":
        if route_result.ok and not route_result.is_estimate:
            delivery_amount = calculate_delivery_fee(route_result.distance_m)
        else:
            delivery_amount = None
    amount = water_amount + container_amount + (delivery_amount or 0)
    peso_effect = (
        int(containers_borrowed) - int(containers_returned)
    ) * CONTAINER_DEPOSIT
    final_payable = amount + peso_effect

    st.subheader("Estimated total")
    amount_col, deposit_col, payable_col = st.columns(3)
    amount_col.metric(
        "Order amount",
        f"₱{amount:,.2f}" if delivery_amount is not None else "Unavailable",
    )
    deposit_col.metric("Container deposit / credit", f"₱{peso_effect:,.2f}")
    payable_col.metric(
        "Final payable",
        f"₱{final_payable:,.2f}" if delivery_amount is not None else "Unavailable",
    )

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
