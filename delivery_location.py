"""OpenStreetMap-compatible location and OSRM routing helpers."""

from dataclasses import dataclass
import math

from geopy.distance import geodesic
import requests
import streamlit as st


STORE_LAT = 7.0644
STORE_LNG = 125.6088
FALLBACK_LAT = STORE_LAT + 0.002
FALLBACK_LNG = STORE_LNG + 0.002
OSRM_ROUTE_URL = "https://router.project-osrm.org/route/v1/driving"


@dataclass(frozen=True)
class RouteResult:
    """Display-ready route details, or an explicitly marked straight-line estimate."""

    distance_m: float | None = None
    duration_seconds: float | None = None
    route_coordinates: tuple[tuple[float, float], ...] | None = None
    is_estimate: bool = False
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.distance_m is not None and self.error is None


class _OSRMRouteError(Exception):
    """Expected OSRM response failure; raised so Streamlit does not cache it."""


def validate_coordinates(latitude: float, longitude: float) -> tuple[float, float]:
    """Validate and normalize a latitude/longitude pair."""
    if (
        isinstance(latitude, bool)
        or isinstance(longitude, bool)
        or not isinstance(latitude, (int, float))
        or not isinstance(longitude, (int, float))
        or not math.isfinite(latitude)
        or not math.isfinite(longitude)
        or not -90 <= latitude <= 90
        or not -180 <= longitude <= 180
    ):
        raise ValueError("Enter a valid latitude and longitude.")
    return float(latitude), float(longitude)


@st.cache_data(ttl=60, show_spinner=False)
def _request_osrm_route(
    store_lat: float,
    store_lng: float,
    cust_lat: float,
    cust_lng: float,
) -> RouteResult:
    url = (
        f"{OSRM_ROUTE_URL}/{store_lng},{store_lat};{cust_lng},{cust_lat}"
        "?overview=full&geometries=geojson"
    )
    try:
        response = requests.get(url, timeout=5)
    except requests.Timeout as error:
        raise _OSRMRouteError("The OSRM routing service timed out.") from error
    except requests.RequestException as error:
        raise _OSRMRouteError("The OSRM routing service could not be reached.") from error

    if not response.ok:
        raise _OSRMRouteError(
            f"The OSRM routing service returned HTTP {response.status_code}."
        )
    try:
        data = response.json()
    except ValueError as error:
        raise _OSRMRouteError("The OSRM response was unreadable.") from error

    routes = data.get("routes") if isinstance(data, dict) else None
    if (
        not isinstance(routes, list)
        or not routes
        or not isinstance(routes[0], dict)
    ):
        raise _OSRMRouteError("OSRM did not return a route for this location.")

    route = routes[0]
    distance = route.get("distance")
    duration = route.get("duration")
    geometry = route.get("geometry")
    coordinates = geometry.get("coordinates") if isinstance(geometry, dict) else None
    if (
        isinstance(distance, bool)
        or not isinstance(distance, (int, float))
        or not math.isfinite(distance)
        or distance < 0
        or isinstance(duration, bool)
        or not isinstance(duration, (int, float))
        or not math.isfinite(duration)
        or duration < 0
        or not isinstance(coordinates, list)
        or not coordinates
    ):
        raise _OSRMRouteError("OSRM returned incomplete route information.")

    route_coordinates: list[tuple[float, float]] = []
    try:
        for coordinate in coordinates:
            if not isinstance(coordinate, list) or len(coordinate) != 2:
                raise ValueError("Invalid route geometry.")
            latitude, longitude = validate_coordinates(
                coordinate[1], coordinate[0]
            )
            route_coordinates.append((latitude, longitude))
    except (TypeError, ValueError) as error:
        raise _OSRMRouteError("OSRM returned invalid route geometry.") from error

    return RouteResult(
        distance_m=float(distance),
        duration_seconds=float(duration),
        route_coordinates=tuple(route_coordinates),
    )


def get_osrm_route(
    store_lat: float,
    store_lng: float,
    cust_lat: float,
    cust_lng: float,
) -> RouteResult:
    """Return OSRM road distance, falling back to geodesic distance if unavailable."""
    try:
        store_lat, store_lng = validate_coordinates(store_lat, store_lng)
        cust_lat, cust_lng = validate_coordinates(cust_lat, cust_lng)
    except ValueError as error:
        return RouteResult(error=str(error))

    try:
        return _request_osrm_route(store_lat, store_lng, cust_lat, cust_lng)
    except _OSRMRouteError:
        try:
            distance_m = geodesic(
                (store_lat, store_lng),
                (cust_lat, cust_lng),
            ).meters
        except ValueError:
            return RouteResult(
                error="Could not calculate a distance for the selected location."
            )
        return RouteResult(distance_m=distance_m, is_estimate=True)


def format_route_duration(duration_seconds: float | None) -> str:
    """Convert route seconds into a short readable duration."""
    if duration_seconds is None:
        return "Unavailable"
    if (
        isinstance(duration_seconds, bool)
        or not math.isfinite(duration_seconds)
        or duration_seconds < 0
    ):
        return "Unavailable"
    seconds = math.ceil(duration_seconds)
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours} hr {minutes} min" if minutes else f"{hours} hr"
    if minutes:
        return f"{minutes} min {seconds} sec" if seconds else f"{minutes} min"
    return f"{seconds} sec"


def calculate_delivery_fee(distance_m: int | float) -> int:
    """Apply the existing ₱10-per-250-meter delivery pricing rule."""
    if (
        isinstance(distance_m, bool)
        or not isinstance(distance_m, (int, float))
        or not math.isfinite(distance_m)
        or distance_m < 0
    ):
        raise ValueError("Delivery distance must be a non-negative number of meters.")
    rounded_distance_m = math.ceil(distance_m)
    if rounded_distance_m <= 249:
        return 0
    return math.ceil((rounded_distance_m - 249) / 250) * 10
