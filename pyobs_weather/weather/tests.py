import sys
from types import ModuleType, SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

# stations/__init__.py imports mcdtelnet, which needs telnetlib (removed in Python 3.13)
try:
    import telnetlib  # noqa: F401
except ModuleNotFoundError:
    stub = ModuleType("telnetlib")
    stub.Telnet = None
    sys.modules["telnetlib"] = stub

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
