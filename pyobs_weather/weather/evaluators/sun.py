from datetime import datetime, timezone

from django.conf import settings

from pyobs_weather.weather.influx import read_sensor_value


class SunAltitude:
    """A switch for the solar altitude with different thresholds for evening and morning.

    Use it to open for flat fields at sunset, but to close before sunrise, so that no daylight falls into the dome."""

    def __init__(self, setting: float = 0.0, rising: float = 0.0):
        """Creates a new SunAltitude evaluator.

        Evaluates to True, if the sun is below the threshold for its current direction. For example, with setting=0
        and rising=-4, it gets good at sunset and bad in the morning, when the sun rises above -4 degrees.

        Args:
            setting: Threshold in degrees for a setting sun, i.e. from local noon to midnight.
            rising: Threshold in degrees for a rising sun, i.e. from local midnight to noon.
        """
        self._setting = setting
        self._rising = rising

    @staticmethod
    def _is_rising(time: datetime) -> bool:
        """Whether the sun is rising, i.e. it is between midnight and noon in local mean solar time.

        That is off by up to 17 minutes from the true solar time, which only matters if a threshold is crossed close
        to noon or midnight.
        """
        utc = time.astimezone(timezone.utc)
        hours = utc.hour + utc.minute / 60 + utc.second / 3600
        return (hours + settings.OBSERVER_LOCATION["longitude"] / 15) % 24 < 12

    def __call__(self, sensor):
        """Evaluates this evaluator.

        Args:
            sensor: Sensor to evaluate.

        Returns:
            Result of evaluation.
        """

        # get last value
        value = read_sensor_value(sensor)

        # non-existing values are always good
        if value is None or value["value"] is None:
            return True

        # are we good?
        return value["value"] < (self._rising if self._is_rising(value["time"]) else self._setting)

    def areas(self) -> list:
        """Returns list of areas for plot: always bad above both thresholds, a warning between them."""

        low, high = sorted((self._setting, self._rising))
        areas = [{"type": "danger", "min": high}]
        if low < high:
            areas.append({"type": "warning", "min": low, "max": high})
        return areas
