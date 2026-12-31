Configuration
#############

All settings are controlled by environment variables — copy ``.env.example`` to ``.env`` and
adjust.

Django
******

``SECRET_KEY`` (default: ``changeme``)
    Django secret key — **change in production**.

``DEBUG`` (default: ``0``)
    Set to ``1`` for development.

``DJANGO_ALLOWED_HOSTS`` (default: ``localhost,127.0.0.1``)
    Comma-separated list of allowed hosts.

``CSRF_TRUSTED_ORIGINS`` (default: ``http://localhost``)
    Comma-separated list of trusted origins.

``ROOT_URL`` (default: ``/``)
    URL prefix the app is served under, if not at the domain root.

``STATIC_ROOT`` (default: ``/static/``)
    Directory for collected static files.

``WEATHER_EVALUATION_MAX_AGE`` (default: ``60``)
    Seconds the last finished evaluation of the sensors may be old before ``/api/current/`` reports
    the weather as bad and ``stale`` (see :doc:`api`). The evaluation runs every 10 seconds.


CORS
****

Web pages on other origins (for example the pyobs web client) can only read the API if it sends CORS
headers. They are sent for ``/api/`` only, never allow cookies, and advertise only ``GET``,
``HEAD`` and ``OPTIONS``. ``history/export/`` needs a login session, which such a page never has.

``CORS_ALLOW_ALL_ORIGINS`` (default: ``1``)
    Allow every origin (``Access-Control-Allow-Origin: *``). The API is public and read-only. Set
    to ``0`` to allow only ``CORS_ALLOWED_ORIGINS``.

``CORS_ALLOWED_ORIGINS`` (default: empty)
    Comma-separated list of allowed origins, e.g. ``https://client.pyobs.org``. Only used when
    ``CORS_ALLOW_ALL_ORIGINS=0``.


Database
********

``SQL_ENGINE`` (default: ``django.db.backends.postgresql``)
    Database backend.

``SQL_DATABASE``, ``SQL_USER``, ``SQL_PASSWORD``, ``SQL_HOST``, ``SQL_PORT``
    Database connection (defaults: ``postgres`` / ``postgres`` / ``postgres`` / ``db`` /
    ``5432``). ``POSTGRES_DB``/``POSTGRES_USER``/``POSTGRES_PASSWORD`` in ``.env.example`` set
    the same values for the ``db`` container itself under Docker Compose — keep both in sync.


Task scheduling (Celery)
*************************

``CELERY_BROKER_URL`` (default: ``amqp://``)
    RabbitMQ connection string for the Celery broker.

``CELERY_RESULT_BACKEND`` (default: ``rpc://``)
    Where Celery task results are stored.


Sensor history (InfluxDB)
***************************

``USE_INFLUX`` (default: ``1``)
    Store/read sensor history from InfluxDB rather than Postgres.

``INFLUXDB_URL``, ``INFLUXDB_TOKEN``, ``INFLUXDB_ORG`` (default URL: ``http://localhost:8086``)
    Connection to the InfluxDB instance.

``INFLUXDB_BUCKET`` (default: ``weather``), ``INFLUXDB_BUCKET_5MIN`` (default: ``weather_average``)
    Buckets for raw readings and 5-minute averages respectively.

``INFLUXDB_MEASUREMENT_AVERAGE`` (default: ``average``)
    Name of the synthetic "Average" station/measurement (see :doc:`architecture`).


Site
****

``OBSERVER_NAME`` (default: ``MONET/N @ McDonald Observatory`` — set this)
    Display name for the site, used as the default ``WINDOW_TITLE`` too.

``OBSERVER_LONGITUDE``, ``OBSERVER_LATITUDE``, ``OBSERVER_ELEVATION`` (defaults: McDonald Observatory's coordinates — set these)
    Site location, used by the built-in "Observer" station to compute solar altitude (see
    :doc:`stations/index`).

``WINDOW_TITLE`` (default: ``Weather at <OBSERVER_NAME>``)
    Browser tab title / frontend header.

``WEATHER_SENSORS`` (default: ``temp,humid,press,windspeed,winddir,rain,skytemp,sunalt``)
    Comma-separated sensor-type codes shown as current values (``/api/current/``,
    ``/api/config/``).

``WEATHER_PLOTS`` (default: ``temp,humid,press,windspeed,winddir,rain,skytemp``)
    Comma-separated sensor-type codes plotted in the history view.

Beyond the environment, weather stations and their evaluators are configured through the Django
admin panel, not env vars or a config file — see :doc:`architecture`.


Keycloak login
**************

Login is optional — leave ``KEYCLOAK_SERVER_URL`` unset (the default) to disable it entirely; the
frontend then hides the login link and every visitor stays anonymous, same as before this feature
existed.

``KEYCLOAK_SERVER_URL`` (default: unset — disables Keycloak login)
    Base URL of the Keycloak server.

``KEYCLOAK_REALM`` (default: ``pyobs``), ``KEYCLOAK_CLIENT_ID`` (default: ``weather``),
``KEYCLOAK_CLIENT_SECRET``
    Realm and client credentials for this deployment.

``KEYCLOAK_REDIRECT_URI``, ``KEYCLOAK_POST_LOGOUT_REDIRECT_URI``
    Absolute URLs registered with the Keycloak client, e.g.
    ``https://weather.example.com/accounts/keycloak/callback/`` and
    ``https://weather.example.com/``.

``KEYCLOAK_IDP_HINT``, ``KEYCLOAK_IDP_LABEL``
    Optional one-click upstream-IdP login (skips Keycloak's own login/IdP-selection page).

``KEYCLOAK_REQUIRED_GROUP`` (default: ``/pyobs-weather``)
    Keycloak group a user must belong to in order to log in — **per-installation, not
    fleet-wide**: if this site is part of a larger deployment, override it to a site-specific
    group name so logging in here doesn't also authorize every other site's instance. Set to an
    empty string to disable the authorization gate (every authenticated Keycloak user would then
    be authorized).

``PASSWORD_LOGIN`` (default: empty)
    Whether local passwords are accepted. Empty: only while Keycloak is not configured. ``1`` or
    ``0`` decides it either way. If Keycloak is down, ``manage.py emergency_link --username <name>``
    on the server prints a login link that works once.

With Keycloak configured, ``/admin/`` is open to users with the client role ``django-admin`` of this
installation's Keycloak client. Without the role a user loses access at the next login, also if it was
given locally.
