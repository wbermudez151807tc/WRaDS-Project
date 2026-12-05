"""About and FAQ page."""

import pandas as pd
import streamlit as st

from shared.constants import WATER_PRICES
from shared.ui_helpers import current_user


def about_page() -> None:
    user = current_user(st.session_state["user_id"])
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
