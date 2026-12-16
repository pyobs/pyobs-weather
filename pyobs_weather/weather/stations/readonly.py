import logging
from typing import List, Optional

from .station import WeatherStation

log = logging.getLogger(__name__)

DEFAULT_SENSORS = ["temp", "humid", "winddir", "windspeed", "press", "rain"]


class ReadOnly(WeatherStation):
    """A read-only weather station that only shows existing values.

    It never fetches anything itself, so it gets no schedule. Some other program writes the values directly to
    InfluxDB, with the station code as measurement and the sensor codes as fields.

    Which sensors the station has is given by the ``sensors`` kwarg, e.g. for a cloud sensor::

        {"sensors": ["temp", "skytemp"]}

    Without it, these sensors are created: temp, humid, winddir, windspeed, press, rain.
    """

    def __init__(self, *args, sensors: Optional[List[str]] = None, **kwargs):
        """Initializes a new read-only weather station.

        Args:
            sensors: Codes of the sensors to create, defaults to temp, humid, winddir, windspeed, press, rain.
        """
        WeatherStation.__init__(self, *args, **kwargs)
        self._sensors = DEFAULT_SENSORS if sensors is None else sensors

    def create_sensors(self):
        """Entry point for creating sensors for this station, creates the sensors given in the constructor."""
        for code in self._sensors:
            self._add_sensor(code)


__all__ = ["ReadOnly"]
