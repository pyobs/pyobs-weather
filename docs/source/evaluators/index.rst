List of evaluators
==================

An evaluator is attached to a sensor in the admin panel and decides every 10 seconds whether the
sensor's last value counts as "good". A sensor is bad if any of its evaluators says so.

**Missing data.** If a sensor has no value (the station stopped delivering, or the reading is older
than the station's ``max_age``), :doc:`boolean`, :doc:`schmitt` and :doc:`switch` all answer
"good". Only :doc:`valid` answers "bad". So attach a ``Valid`` evaluator to every sensor of a real
station that the weather decision depends on, otherwise a dead weather station keeps the weather
"good".

**The average station is not evaluated.** Evaluators attached to the sensors of the average station
(``Average``) never run for the good/bad decision. They only define the coloured areas in the plots
(their ``areas()``). To protect against missing data, put the ``Valid`` evaluator on the sensors of
the stations that deliver the data, not on the average station.

**Errors.** If an evaluator fails (for example InfluxDB cannot be reached, or its arguments are
wrong), the error is logged, the other evaluators and sensors are still evaluated, and that sensor is
bad immediately, without its ``delay_bad``/``delay_good``.

.. toctree::
   :maxdepth: 2

   boolean
   schmitt
   switch
   valid
