from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from django.test import TestCase as DjangoTestCase, override_settings
from django_celery_beat.models import IntervalSchedule, PeriodicTask

from pyobs_weather.weather.evaluators import SunAltitude, Switch
from pyobs_weather.weather.models import Evaluator, EvaluationStatus, GoodWeather, Sensor, SensorType, Station
from pyobs_weather.weather.stations import McDonaldVt100
from pyobs_weather.weather.stations.station import WeatherStation
from pyobs_weather.weather.tasks import evaluate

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


class SwitchAreasTest(TestCase):
    def _check(self, switch, value, good):
        with patch("pyobs_weather.weather.evaluators.switch.read_sensor_value", return_value={"value": value}):
            self.assertIs(switch(None), good)

        # a value is bad, if and only if it is in the danger area
        (area,) = switch.areas()
        self.assertEqual(area["type"], "danger")
        in_area = area.get("min", float("-inf")) <= value <= area.get("max", float("inf"))
        self.assertIs(in_area, not good)

    def test_night_telescope_is_bad_when_sun_is_up(self):
        switch = Switch(threshold=0)
        self.assertEqual(switch.areas(), [{"type": "danger", "min": 0}])
        self._check(switch, -30, good=True)
        self._check(switch, 30, good=False)

    def test_solar_telescope_is_good_when_sun_is_up(self):
        switch = Switch(threshold=15, invert=True)
        self.assertEqual(switch.areas(), [{"type": "danger", "max": 15}])
        self._check(switch, 30, good=True)
        self._check(switch, 10, good=False)


MCDONALD = {"longitude": -104.0217, "latitude": 30.6717, "elevation": 2075.0}


@override_settings(OBSERVER_LOCATION=MCDONALD)
class SunAltitudeTest(DjangoTestCase):
    """Times and altitudes are from the night 2026-12-26 at McDonald."""

    def _evaluate(self, evaluator, altitude, *time):
        value = {"value": altitude, "time": datetime(2026, 12, *time, tzinfo=timezone.utc)}
        with patch("pyobs_weather.weather.evaluators.sun.read_sensor_value", return_value=value):
            return evaluator(None)

    def test_evening_uses_the_setting_threshold(self):
        sun = SunAltitude(setting=0, rising=-4)
        self.assertIs(self._evaluate(sun, 0.1, 26, 23, 57), False)
        self.assertIs(self._evaluate(sun, -0.1, 26, 23, 58), True)
        self.assertIs(self._evaluate(sun, -3.0, 27, 0, 13), True)  # after midnight UTC

    def test_morning_uses_the_rising_threshold(self):
        sun = SunAltitude(setting=0, rising=-4)
        self.assertIs(self._evaluate(sun, -5.0, 27, 13, 30), True)
        self.assertIs(self._evaluate(sun, -3.9, 27, 13, 37), False)
        self.assertIs(self._evaluate(sun, 0.1, 27, 13, 57), False)

    def test_noon_and_midnight(self):
        sun = SunAltitude(setting=0, rising=-4)
        for time in ((26, 18, 30), (26, 19, 30)):
            self.assertIs(self._evaluate(sun, 36.0, *time), False)
        for time in ((27, 6, 30), (27, 7, 30)):
            self.assertIs(self._evaluate(sun, -82.0, *time), True)

    def test_east_of_greenwich(self):
        sun = SunAltitude(setting=0, rising=-4)
        with override_settings(OBSERVER_LOCATION={**MCDONALD, "longitude": 149.0}):
            self.assertIs(self._evaluate(sun, -2.0, 26, 9, 30), True)  # evening
            self.assertIs(self._evaluate(sun, -2.0, 26, 18, 45), False)  # morning

    def test_missing_value_is_good(self):
        for value in (None, {"value": None, "time": None}):
            with patch("pyobs_weather.weather.evaluators.sun.read_sensor_value", return_value=value):
                self.assertIs(SunAltitude()(None), True)

    def test_areas(self):
        danger = {"type": "danger", "min": 0}
        self.assertEqual(SunAltitude(setting=0, rising=-4).areas(), [danger, {"type": "warning", "min": -4, "max": 0}])
        self.assertEqual(SunAltitude(setting=0, rising=0).areas(), [danger])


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


class ReadOnlySensorsTest(DjangoTestCase):
    def _codes(self, station):
        return sorted(station.sensor_set.values_list("type__code", flat=True))

    def test_without_sensors_kwarg_the_old_default_sensors_are_created(self):
        station = Station.objects.create(
            code="thiesws", name="Thies", class_name="pyobs_weather.weather.stations.readonly.ReadOnly"
        )
        self.assertEqual(self._codes(station), ["humid", "press", "rain", "temp", "winddir", "windspeed"])

    def test_sensors_kwarg_creates_exactly_these_sensors(self):
        station = Station.objects.create(
            code="boltwood",
            name="Boltwood",
            class_name="pyobs_weather.weather.stations.readonly.ReadOnly",
            kwargs='{"sensors": ["temp", "skytemp"]}',
        )
        self.assertEqual(self._codes(station), ["skytemp", "temp"])

        # saving again (e.g. in the admin) must not add the default sensors
        station.save()
        self.assertEqual(self._codes(station), ["skytemp", "temp"])

    def test_unknown_sensor_code_raises(self):
        with self.assertRaises(ValueError):
            Station.objects.create(
                code="x",
                name="X",
                class_name="pyobs_weather.weather.stations.readonly.ReadOnly",
                kwargs='{"sensors": ["nosuchsensor"]}',
            )


class _NoSensors:
    def __init__(self, station, **kwargs):
        pass

    def create_sensors(self):
        pass


class _Good:
    def __call__(self, sensor):
        return True


class _Raises:
    def __call__(self, sensor):
        raise RuntimeError("InfluxDB is down")


class EvaluateTest(DjangoTestCase):
    def setUp(self):
        self.station = Station.objects.create(code="s", name="S", class_name="pyobs_weather.weather.tests._NoSensors")
        self.good_eva = Evaluator.objects.create(name="good", class_name="pyobs_weather.weather.tests._Good")
        self.bad_eva = Evaluator.objects.create(name="raises", class_name="pyobs_weather.weather.tests._Raises")

    def _sensor(self, code, evaluators, **kwargs):
        sensor_type = SensorType.objects.create(code=code, name=code, unit="")
        sensor = Sensor.objects.create(station=self.station, type=sensor_type, **kwargs)
        sensor.evaluators.set(evaluators)
        return sensor

    def test_all_good_is_stored_and_the_evaluation_is_marked_as_done(self):
        sensor = self._sensor("a", [self.good_eva])

        evaluate()

        sensor.refresh_from_db()
        self.assertTrue(sensor.good)
        self.assertTrue(GoodWeather.objects.get().good)
        self.assertIsNotNone(EvaluationStatus.last())

    def test_a_failing_evaluator_makes_its_sensor_bad_and_the_others_are_still_evaluated(self):
        broken = self._sensor("a", [self.bad_eva])
        fine = self._sensor("b", [self.good_eva])

        with self.assertLogs("pyobs_weather.weather.tasks", level="ERROR"):
            evaluate()

        broken.refresh_from_db()
        fine.refresh_from_db()
        self.assertIs(broken.good, False)
        self.assertIsNotNone(broken.since)
        self.assertIs(fine.good, True)
        self.assertIs(GoodWeather.objects.get().good, False)
        self.assertIsNotNone(EvaluationStatus.last())

    def test_a_failing_evaluator_is_bad_without_waiting_for_the_delay(self):
        sensor = self._sensor("a", [self.bad_eva], good=True, delay_bad=3600)

        with self.assertLogs("pyobs_weather.weather.tasks", level="ERROR"):
            evaluate()

        sensor.refresh_from_db()
        self.assertIs(sensor.good, False)


class EvaluateAverageTest(DjangoTestCase):
    """Two stations measuring rain, with Valid only on the average station."""

    def setUp(self):
        self.rain = SensorType.objects.create(code="rain", name="Raining", unit="")
        rain = Evaluator.objects.create(
            name="rain", class_name="pyobs_weather.weather.evaluators.Boolean", kwargs='{"invert": true}'
        )
        valid = Evaluator.objects.create(name="valid", class_name="pyobs_weather.weather.evaluators.Valid")
        for code, evaluators in (("ours", [rain]), ("mcd", [rain]), ("average", [rain, valid])):
            station = Station.objects.create(
                code=code, name=code, class_name="pyobs_weather.weather.tests._NoSensors"
            )
            Sensor.objects.create(station=station, type=self.rain).evaluators.set(evaluators)

    def _evaluate(self, **values):
        def read(sensor):
            value = values.get(sensor.station.code)
            return None if value is None else {"value": value, "time": datetime.now(timezone.utc)}

        with patch("pyobs_weather.weather.evaluators.boolean.read_sensor_value", read), patch(
            "pyobs_weather.weather.evaluators.valid.read_sensor_value", read
        ):
            evaluate()
        return GoodWeather.objects.order_by("-id").first().good

    def test_one_missing_station_is_good(self):
        self.assertIs(self._evaluate(ours=0.0, average=0.0), True)

    def test_no_data_at_all_is_bad(self):
        self.assertIs(self._evaluate(), False)
        self.assertIs(Sensor.objects.get(station__code="average").good, False)

    def test_rain_at_one_station_is_bad(self):
        self.assertIs(self._evaluate(ours=0.0, mcd=1.0, average=0.5), False)

    def test_inactive_station_is_ignored(self):
        Station.objects.filter(code="mcd").update(active=False)
        self.assertIs(self._evaluate(ours=0.0, mcd=1.0, average=0.0), True)

    def test_inactive_sensor_is_ignored(self):
        Sensor.objects.filter(station__code="mcd").update(active=False)
        self.assertIs(self._evaluate(ours=0.0, mcd=1.0, average=0.0), True)
