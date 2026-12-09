from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from django.test import TestCase as DjangoTestCase
from django_celery_beat.models import IntervalSchedule, PeriodicTask

from pyobs_weather.weather.models import Station
from pyobs_weather.weather.stations import McDonaldVt100
from pyobs_weather.weather.stations.station import WeatherStation

VT100_PAGE = (
    "\x1b[H\x1b[2J\x1b[40m\x1b[32m                   Wed Dec  9 10:52:28 CST 2026\n"
    "          MT. LOCKE WEATHER TOWER  +  NWS RADAR WARNINGS\n"
    "___________________________________________________________________\n"
    "DATE       TIME | TEMP  RH  DEWPT|WIND GUST WDIR|PRESSURE|DUST|RAIN\n"
    "YYYY-MM-DD UTC  | DEG_F  %  DEG_F|MPH  MPH  DEG |INCH_HG |KCNT|Y?N \n"
    "2026-12-09 16:50  39.2  67  29.2   10   17  282   23.615     3  N \n"
    "2026-12-09 16:45  38.8  67  28.8    7   15  316   23.612     2  N \n"
)


class McDonaldVt100Test(TestCase):
    def test_update_parses_current_row(self):
        values = {}
        with patch("pyobs_weather.weather.stations.mcdvt100.requests.get") as get, patch.object(
            WeatherStation, "_add_value", lambda self, code, time, value: values.__setitem__(code, value)
        ):
            get.return_value = SimpleNamespace(status_code=200, text=VT100_PAGE)
            McDonaldVt100(SimpleNamespace(code="mcd")).update()

        self.assertAlmostEqual(values["temp"], 4.0)
        self.assertAlmostEqual(values["humid"], 67.0)
        self.assertAlmostEqual(values["press"], 23.615 * 33.86389)
        self.assertAlmostEqual(values["windspeed"], 10 * 1.609344)  # mph -> km/h, not the gust
        self.assertAlmostEqual(values["winddir"], 282.0)
        self.assertAlmostEqual(values["particles"], 3000 * 3.2808**3)
        self.assertEqual(values["rain"], 0.0)


class ReadSensorValueWindowTest(TestCase):
    def test_window_comes_from_station_max_age(self):
        from pyobs_weather.weather import influx

        queries = []

        class Result:
            def to_values(self, columns):
                return []

        class Client:
            def query_api(self):
                return self

            def query(self, org, query):
                queries.append(query)
                return Result()

        sensor = SimpleNamespace(
            station=SimpleNamespace(code="mcd", max_age=420), type=SimpleNamespace(code="temp")
        )
        with patch.object(influx, "get_client", return_value=Client()):
            self.assertIsNone(influx.read_sensor_value(sensor))
        self.assertIn("range(start: -420s)", queries[0])


class StationHttpTimeoutTest(TestCase):
    def test_json_station_does_not_wait_forever(self):
        from pyobs_weather.weather.stations import JSON
        from pyobs_weather.weather.stations.station import HTTP_TIMEOUT

        station = JSON(url="http://example.invalid/w.json", fields={}, station=SimpleNamespace(code="x"))
        with patch("pyobs_weather.weather.stations.json.requests.get") as get:
            get.return_value = SimpleNamespace(status_code=500)
            station.update()

        self.assertEqual(get.call_args.kwargs["timeout"], HTTP_TIMEOUT)


class StationsPackageTest(TestCase):
    def test_package_imports_without_telnetlib(self):
        # telnetlib is gone in Python 3.13, mcdtelnet must only need it once a station uses it
        import importlib
        import sys

        with patch.dict(sys.modules, {"telnetlib": None}):
            sys.modules.pop("pyobs_weather.weather.stations.mcdtelnet", None)
            module = importlib.import_module("pyobs_weather.weather.stations.mcdtelnet")
            self.assertTrue(hasattr(module, "McDonaldTelnet"))


class StationScheduleTest(DjangoTestCase):
    def setUp(self):
        self.interval = IntervalSchedule.objects.create(every=10, period=IntervalSchedule.SECONDS)

    def _names(self):
        return sorted(PeriodicTask.objects.filter(task__endswith="update_stations").values_list("name", flat=True))

    def test_renaming_a_station_replaces_its_periodic_task(self):
        station = Station.objects.create(
            code="a", name="Old", class_name="pyobs_weather.weather.tests._NoSensors", interval=self.interval
        )
        self.assertEqual(self._names(), ["Old"])

        station.name = "New"
        station.save()

        self.assertEqual(self._names(), ["New"])

    def test_saving_again_keeps_exactly_one_periodic_task(self):
        station = Station.objects.create(
            code="a", name="Same", class_name="pyobs_weather.weather.tests._NoSensors", interval=self.interval
        )
        station.save()

        self.assertEqual(self._names(), ["Same"])


class _NoSensors:
    def __init__(self, station, **kwargs):
        pass

    def create_sensors(self):
        pass
