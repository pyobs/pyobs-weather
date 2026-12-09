import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from pyobs_weather.weather.models import EvaluationStatus, Sensor, SensorType, Station


class _TestStationHandler:
    """Minimal station handler for tests, so no real station class (hardware, network) is involved."""

    def __init__(self, station, **kwargs):
        self._station = station

    def create_sensors(self):
        for code, name, unit in [
            ("temp", "Temperature", "°C"),
            ("humid", "Relative humidity", "%"),
        ]:
            sensor_type, _ = SensorType.objects.get_or_create(code=code, defaults={"name": name, "unit": unit})
            Sensor.objects.get_or_create(station=self._station, type=sensor_type)


class MeViewTests(TestCase):
    def test_anonymous_user_is_not_authenticated(self):
        response = self.client.get(reverse("me"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content), {"authenticated": False, "username": None})

    def test_logged_in_user_is_authenticated(self):
        user = User.objects.create_user(username="someone", password="secret")
        self.client.force_login(user)

        response = self.client.get(reverse("me"))

        self.assertEqual(json.loads(response.content), {"authenticated": True, "username": "someone"})


class HistoryExportViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.station = Station.objects.create(
            code="teststation",
            name="Test Station",
            class_name="pyobs_weather.api.tests._TestStationHandler",
            history=True,
            active=True,
        )
        cls.no_history_station = Station.objects.create(
            code="nohistory",
            name="No History Station",
            class_name="pyobs_weather.api.tests._TestStationHandler",
            history=False,
            active=True,
        )

    def _login(self):
        user = User.objects.create_user(username="someone", password="secret")
        self.client.force_login(user)

    def _url(self, code):
        return reverse("history_export", args=[code])

    def test_anonymous_user_gets_401(self):
        response = self.client.get(self._url("teststation"), {"start": "2026-01-01", "end": "2026-01-02"})
        self.assertEqual(response.status_code, 401)

    def test_missing_dates_returns_400(self):
        self._login()
        response = self.client.get(self._url("teststation"))
        self.assertEqual(response.status_code, 400)

    def test_station_without_history_returns_404(self):
        self._login()
        response = self.client.get(self._url("nohistory"), {"start": "2026-01-01", "end": "2026-01-02"})
        self.assertEqual(response.status_code, 404)

    def test_unknown_station_returns_404(self):
        self._login()
        response = self.client.get(self._url("doesnotexist"), {"start": "2026-01-01", "end": "2026-01-02"})
        self.assertEqual(response.status_code, 404)

    @patch("pyobs_weather.api.views.read_sensor_values")
    def test_authenticated_user_gets_formatted_csv_with_blanks_for_missing_data(self, mock_read):
        # only "temp" has any data -- "humid" (the other sensor _TestStationHandler creates)
        # should still get a column, just with blank cells, not be dropped or error
        def fake_read(sensor, start, end, agg_type="mean"):
            if sensor.type.code != "temp":
                return []
            return [{"time": "2026-01-01T00:00:00Z", "value": {"mean": 12.3456, "min": 12.0, "max": 12.5}[agg_type]}]

        mock_read.side_effect = fake_read
        self._login()

        response = self.client.get(self._url("teststation"), {"start": "2026-01-01", "end": "2026-01-02"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/csv")
        self.assertIn('attachment; filename="teststation_2026-01-01_2026-01-02.csv"', response["Content-Disposition"])

        content = b"".join(response.streaming_content).decode()
        rows = [line.split(",") for line in content.strip().split("\r\n")]
        header, data_row = rows[0], rows[1]

        self.assertEqual(len(rows), 2)  # header + one timestamp row
        self.assertEqual(data_row[0], "2026-01-01T00:00:00Z")
        self.assertEqual(data_row[header.index("temp_mean")], "12.35")  # formatted to 2 decimals
        self.assertEqual(data_row[header.index("humid_mean")], "")  # no data -> blank, not dropped

    @patch("pyobs_weather.api.views.read_sensor_values")
    def test_empty_range_returns_header_only(self, mock_read):
        mock_read.return_value = []
        self._login()

        response = self.client.get(self._url("teststation"), {"start": "2026-01-01", "end": "2026-01-02"})

        self.assertEqual(response.status_code, 200)
        content = b"".join(response.streaming_content).decode()
        rows = content.strip().split("\r\n")
        self.assertEqual(len(rows), 1)  # header row only, no crash
        self.assertEqual(rows[0].split(",")[0], "timestamp")

    def test_unparseable_date_returns_400(self):
        self._login()
        response = self.client.get(self._url("teststation"), {"start": "not-a-date", "end": "2026-01-02"})
        self.assertEqual(response.status_code, 400)

    def test_end_before_start_returns_400(self):
        self._login()
        response = self.client.get(self._url("teststation"), {"start": "2026-01-05", "end": "2026-01-01"})
        self.assertEqual(response.status_code, 400)

    @patch("pyobs_weather.api.views.read_sensor_values")
    def test_end_equal_start_is_a_valid_single_day_range(self, mock_read):
        # a bare end date is exclusive at the Influx layer, so start == end must still yield a
        # full day's range rather than being rejected as an empty/inverted one
        mock_read.return_value = []
        self._login()
        response = self.client.get(self._url("teststation"), {"start": "2026-01-01", "end": "2026-01-01"})
        self.assertEqual(response.status_code, 200)

    @patch("pyobs_weather.api.views.read_sensor_values")
    def test_bare_end_date_is_treated_as_inclusive(self, mock_read):
        # data timestamped exactly at the end date's midnight must be included -- InfluxDB's
        # range() stop is exclusive, so this only passes if the view bumps a bare end date by a day
        def fake_read(sensor, start, end, agg_type="mean"):
            if sensor.type.code != "temp" or agg_type != "mean":
                return []
            return [{"time": "2026-01-02T00:00:00Z", "value": 5.0}]

        mock_read.side_effect = fake_read
        self._login()

        response = self.client.get(self._url("teststation"), {"start": "2026-01-01", "end": "2026-01-02"})

        content = b"".join(response.streaming_content).decode()
        self.assertIn("2026-01-02T00:00:00Z", content)

    @patch("pyobs_weather.api.views.read_sensor_values")
    def test_timezone_aware_input_is_normalized_to_utc(self, mock_read):
        seen_ranges = []

        def fake_read(sensor, start, end, agg_type="mean"):
            seen_ranges.append((start, end))
            return []

        mock_read.side_effect = fake_read
        self._login()

        # 2026-01-01T00:00:00+02:00 == 2025-12-31T22:00:00Z
        response = self.client.get(
            self._url("teststation"), {"start": "2026-01-01T00:00:00+02:00", "end": "2026-01-02"}
        )

        self.assertEqual(response.status_code, 200)
        start_seen = seen_ranges[0][0]
        self.assertIsNone(start_seen.tzinfo)
        self.assertEqual(start_seen.hour, 22)
        self.assertEqual(start_seen.day, 31)


class CorsTests(TestCase):
    """The web client on another origin has to be able to read the API (and only the API)."""

    ORIGIN = "https://client.pyobs.org"

    def test_simple_get_from_another_origin_is_allowed(self):
        response = self.client.get(reverse("config"), headers={"Origin": self.ORIGIN})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Access-Control-Allow-Origin"], "*")
        self.assertNotIn("Access-Control-Allow-Credentials", response)

    def test_preflight_is_answered_without_touching_the_view(self):
        # /api/current/ would need a station in the database; a preflight must not get that far
        response = self.client.options(
            reverse("current"),
            headers={"Origin": self.ORIGIN, "Access-Control-Request-Method": "GET"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Access-Control-Allow-Origin"], "*")
        allowed = [m.strip() for m in response["Access-Control-Allow-Methods"].split(",")]
        self.assertEqual(sorted(allowed), ["GET", "HEAD", "OPTIONS"])
        self.assertNotIn("Access-Control-Allow-Credentials", response)

    def test_only_the_api_gets_cors_headers(self):
        response = self.client.get("/favicon.ico", headers={"Origin": self.ORIGIN})

        self.assertNotIn("Access-Control-Allow-Origin", response)

    def test_no_header_without_an_origin(self):
        response = self.client.get(reverse("config"))

        self.assertNotIn("Access-Control-Allow-Origin", response)

    @override_settings(CORS_ALLOW_ALL_ORIGINS=False, CORS_ALLOWED_ORIGINS=["https://client.pyobs.org"])
    def test_can_be_restricted_to_listed_origins(self):
        allowed = self.client.get(reverse("config"), headers={"Origin": self.ORIGIN})
        other = self.client.get(reverse("config"), headers={"Origin": "https://evil.example"})

        self.assertEqual(allowed["Access-Control-Allow-Origin"], self.ORIGIN)
        self.assertNotIn("Access-Control-Allow-Origin", other)

    def test_url_regex_covers_the_api_under_the_root_url(self):
        # ROOT_URL is the prefix the whole app is served under (settings.py), the API sits below it
        self.assertRegex(settings.ROOT_URL + "api/current/", settings.CORS_URLS_REGEX)
        self.assertNotRegex(settings.ROOT_URL + "admin/", settings.CORS_URLS_REGEX)


class NotFoundTests(TestCase):
    """A missing station, sensor or type is a 404, not a server error."""

    @classmethod
    def setUpTestData(cls):
        cls.station = Station.objects.create(
            code="teststation",
            name="Test Station",
            class_name="pyobs_weather.api.tests._TestStationHandler",
            active=True,
        )
        cls.inactive = Station.objects.create(
            code="inactive",
            name="Inactive Station",
            class_name="pyobs_weather.api.tests._TestStationHandler",
            active=False,
        )

    def test_unknown_station(self):
        self.assertEqual(self.client.get(reverse("station_detail", args=["nope"])).status_code, 404)

    def test_inactive_station_is_not_exposed(self):
        self.assertEqual(self.client.get(reverse("station_detail", args=["inactive"])).status_code, 404)
        self.assertEqual(self.client.get(reverse("sensor_detail", args=["inactive", "temp"])).status_code, 404)

    def test_unknown_sensor_of_a_known_station(self):
        self.assertEqual(self.client.get(reverse("sensor_detail", args=["teststation", "nope"])).status_code, 404)

    def test_unknown_station_for_a_sensor(self):
        self.assertEqual(self.client.get(reverse("sensor_detail", args=["nope", "temp"])).status_code, 404)

    def test_unknown_sensor_type_in_history(self):
        self.assertEqual(self.client.get(reverse("history", args=["nope"])).status_code, 404)

    def test_current_without_average_station(self):
        self.assertEqual(self.client.get(reverse("current")).status_code, 404)


class CurrentStaleTests(TestCase):
    """/api/current/ must not keep saying "good" when nobody evaluates the sensors anymore."""

    @classmethod
    def setUpTestData(cls):
        cls.average = Station.objects.create(
            code="average", name="Average", class_name="pyobs_weather.api.tests._TestStationHandler"
        )
        cls.station = Station.objects.create(
            code="teststation", name="Test Station", class_name="pyobs_weather.api.tests._TestStationHandler"
        )
        Sensor.objects.filter(station=cls.station, type__code="temp").update(good=True)

    def _current(self):
        with patch("pyobs_weather.api.views.read_sensor_value", return_value=None):
            return json.loads(self.client.get(reverse("current")).content)

    def test_never_evaluated_is_stale_and_bad(self):
        data = self._current()

        self.assertTrue(data["stale"])
        self.assertFalse(data["good"])
        self.assertIsNone(data["evaluated_at"])

    def test_recent_evaluation_is_taken_as_it_is(self):
        EvaluationStatus.mark(datetime.now(timezone.utc) - timedelta(seconds=10))

        data = self._current()

        self.assertFalse(data["stale"])
        self.assertTrue(data["good"])
        self.assertIsNotNone(data["evaluated_at"])

    def test_old_evaluation_is_stale_and_bad_even_though_the_sensors_say_good(self):
        EvaluationStatus.mark(datetime.now(timezone.utc) - timedelta(seconds=120))

        data = self._current()

        self.assertTrue(data["stale"])
        self.assertFalse(data["good"])
        self.assertTrue(data["sensors"]["temp"]["good"])

    @override_settings(WEATHER_EVALUATION_MAX_AGE=300)
    def test_the_limit_is_configurable(self):
        EvaluationStatus.mark(datetime.now(timezone.utc) - timedelta(seconds=120))

        self.assertFalse(self._current()["stale"])
