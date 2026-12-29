import importlib
import json
import logging
from datetime import datetime, timezone
from typing import Any


from pyobs_weather.celery import app
from pyobs_weather.weather.models import EvaluationStatus, GoodWeather
from pyobs_weather.weather.utils import get_class

log = logging.getLogger(__name__)

_evaluator_cache: dict[tuple[str, str], Any] = {}


@app.task
def update_stations(station_code: str):
    from pyobs_weather.weather.models import Station

    # get station
    station = Station.objects.get(code=station_code)

    # not active?
    if not station.active:
        return

    # get class and update station
    kls = get_class(station.class_name)
    obj = kls(**json.loads(station.kwargs), station=station)
    obj.update()


def create_evaluator(evaluator):
    key = (evaluator.class_name, evaluator.kwargs or "")
    if key not in _evaluator_cache:
        module = evaluator.class_name[:evaluator.class_name.rfind('.')]
        class_name = evaluator.class_name[evaluator.class_name.rfind('.') + 1:]
        kls = getattr(importlib.import_module(module), class_name)
        kwargs = {} if evaluator.kwargs is None else json.loads(evaluator.kwargs)
        _evaluator_cache[key] = kls(**kwargs)
    return _evaluator_cache[key]


@app.task
def evaluate():
    from pyobs_weather.weather.models import Station

    # get now
    now = datetime.now(timezone.utc)

    # let's see, whether we find any sensor that's not evaluated to good
    all_good = True

    # loop all active stations, including the average station
    for station in Station.objects.filter(active=True):
        # loop all active sensors at station
        for sensor in station.sensor_set.filter(active=True):
            # init good
            is_good = True

            # evaluate all evaluators; one that fails (InfluxDB down, bad kwargs, ...) must not stop the
            # others, and a sensor that can't be evaluated is not good
            was_evaluated = False
            failed = False
            for evaluator in sensor.evaluators.all():
                try:
                    # get evaluator
                    eva = create_evaluator(evaluator)

                    # and evaluate
                    res = eva(sensor)
                except Exception:
                    log.exception("Could not evaluate %s at %s with %s.", sensor.type.code, station.code, evaluator.name)
                    failed = True
                    continue
                is_good = is_good and res
                was_evaluated = True

            # failed? then bad, right away, without any delay
            if failed:
                if sensor.good is not False:
                    sensor.since = datetime.now(timezone.utc)
                sensor.good = False
                sensor.good_since = None
                sensor.save()
                all_good = False
                continue

            # has not been evaluated?
            if not was_evaluated:
                # reset is_good
                is_good = None

            # status changed?
            if is_good is not None and is_good != sensor.good:
                # set good/bad since, if necessary
                if is_good is True:
                    if sensor.good_since is None:
                        sensor.good_since = now
                    sensor.bad_since = None
                else:
                    if sensor.bad_since is None:
                        sensor.bad_since = now
                    sensor.good_since = None
            else:
                # reset both
                sensor.good_since = None
                sensor.bad_since = None

            # if there's a delay, we may want to switch back
            if sensor.good and sensor.bad_since and (now - sensor.bad_since).total_seconds() < sensor.delay_bad:
                is_good = True
            if not sensor.good and sensor.good_since and (now - sensor.good_since).total_seconds() < sensor.delay_good:
                is_good = False

            # did status still change?
            if is_good is not None and is_good != sensor.good:
                # then store time
                sensor.since = datetime.now(timezone.utc)

            # store it
            sensor.good = is_good
            sensor.save()

            # found one that's not good?
            if is_good is False:
                all_good = False

    # get current GoodWeather status
    current_good = GoodWeather.objects.order_by('-time').first()
    if current_good is None or current_good.good != all_good:
        # status has changed, store it
        GoodWeather.objects.create(good=all_good)

    # done, tell the API that someone is evaluating
    EvaluationStatus.mark(datetime.now(timezone.utc))
