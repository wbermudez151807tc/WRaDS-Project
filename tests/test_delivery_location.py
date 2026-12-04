import unittest
from unittest.mock import patch

import requests

import delivery_location


class FakeResponse:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self.ok = 200 <= status_code < 400
        self._payload = payload

    def json(self) -> dict:
        return self._payload


class DeliveryLocationTests(unittest.TestCase):
    def setUp(self) -> None:
        delivery_location._request_osrm_route.clear()

    def test_osrm_request_uses_lon_lat_and_converts_route_geometry(self) -> None:
        response = FakeResponse(
            200,
            {
                "code": "Ok",
                "routes": [
                    {
                        "distance": 1234.5,
                        "duration": 321,
                        "geometry": {
                            "coordinates": [
                                [125.6088, 7.0644],
                                [125.6, 7.1],
                            ]
                        },
                    }
                ],
            },
        )
        with patch.object(
            delivery_location.requests,
            "get",
            return_value=response,
        ) as get:
            result = delivery_location.get_osrm_route(
                7.0644,
                125.6088,
                7.1,
                125.6,
            )

        self.assertTrue(result.ok)
        self.assertFalse(result.is_estimate)
        self.assertEqual(result.distance_m, 1234.5)
        self.assertEqual(result.duration_seconds, 321)
        self.assertEqual(
            result.route_coordinates,
            ((7.0644, 125.6088), (7.1, 125.6)),
        )
        self.assertEqual(
            get.call_args.args[0],
            (
                f"{delivery_location.OSRM_ROUTE_URL}/"
                "125.6088,7.0644;125.6,7.1?overview=full&geometries=geojson"
            ),
        )
        self.assertEqual(get.call_args.kwargs["timeout"], 5)

    def test_timeout_falls_back_to_geodesic_estimate(self) -> None:
        with patch.object(
            delivery_location.requests,
            "get",
            side_effect=requests.Timeout,
        ):
            result = delivery_location.get_osrm_route(
                7.0644,
                125.6088,
                7.1,
                125.6,
            )

        expected_distance = delivery_location.geodesic(
            (7.0644, 125.6088),
            (7.1, 125.6),
        ).meters
        self.assertTrue(result.ok)
        self.assertTrue(result.is_estimate)
        self.assertAlmostEqual(result.distance_m, expected_distance)
        self.assertIsNone(result.duration_seconds)
        self.assertIsNone(result.route_coordinates)

    def test_osrm_error_falls_back_without_caching_the_error(self) -> None:
        responses = [
            FakeResponse(503, {}),
            FakeResponse(
                200,
                {
                    "routes": [
                        {
                            "distance": 850,
                            "duration": 90,
                            "geometry": {"coordinates": [[125.6, 7.1]]},
                        }
                    ]
                },
            ),
        ]
        with patch.object(
            delivery_location.requests,
            "get",
            side_effect=responses,
        ) as get:
            first = delivery_location.get_osrm_route(7.0644, 125.6088, 7.15, 125.65)
            second = delivery_location.get_osrm_route(7.0644, 125.6088, 7.15, 125.65)

        self.assertTrue(first.is_estimate)
        self.assertTrue(second.ok)
        self.assertFalse(second.is_estimate)
        self.assertEqual(get.call_count, 2)

    def test_invalid_coordinates_do_not_call_osrm(self) -> None:
        with patch.object(delivery_location.requests, "get") as get:
            result = delivery_location.get_osrm_route(91, 125.6, 7.1, 125.6)

        self.assertFalse(result.ok)
        self.assertIn("valid latitude", result.error)
        get.assert_not_called()

    def test_duration_and_delivery_fee_formatting(self) -> None:
        self.assertEqual(delivery_location.format_route_duration(3661), "1 hr 1 min")
        self.assertEqual(delivery_location.format_route_duration(None), "Unavailable")
        self.assertEqual(delivery_location.calculate_delivery_fee(249), 0)
        self.assertEqual(delivery_location.calculate_delivery_fee(250), 10)
        self.assertEqual(delivery_location.calculate_delivery_fee(500.1), 20)


if __name__ == "__main__":
    unittest.main()
