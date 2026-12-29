List of evaluators
==================

An evaluator is attached to a sensor in the admin panel and decides every 10 seconds whether the
sensor's last value counts as "good". A sensor is bad if any of its evaluators says so.

**Missing data.** If a sensor has no value (the station stopped delivering, or the reading is older
than the station's ``max_age``), :doc:`boolean`, :doc:`schmitt`, :doc:`sun` and :doc:`switch` all answer
"good". Only :doc:`valid` answers "bad". So every sensor type that the weather decision depends on
needs a ``Valid`` evaluator somewhere, otherwise a dead weather station keeps the weather "good".

**Where to put** ``Valid``. Usually on the sensors of the average station: they have a value as long as
at least one station delivers one, so a single dead station does not make the weather bad. Only
sensors with "Whether to use this in average" set count for that. On the sensor of a real station,
``Valid`` makes the weather bad as soon as that one station stops delivering, whatever the others say.

**All stations count.** A bad value at any active station makes the weather bad, even if the average is
still good. Inactive stations and sensors are not evaluated.

**Errors.** If an evaluator fails (for example InfluxDB cannot be reached, or its arguments are
wrong), the error is logged, the other evaluators and sensors are still evaluated, and that sensor is
bad immediately, without its ``delay_bad``/``delay_good``.

.. toctree::
   :maxdepth: 2

   boolean
   schmitt
   sun
   switch
   valid
