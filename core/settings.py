import os

import environ
from corsheaders.defaults import default_headers
from csp.constants import NONCE, SELF
from django.contrib.messages import constants as message_constants
from django.utils.translation import gettext_lazy as trans

env = environ.Env(
    # set casting, default value
    DEBUG=(bool, False)
)


def keep_only_username(event, hint):
    user = event.get("user")
    if user:
        event["user"] = {"username": user.get("username")}
    return event


# Set the project base directory
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Take environment variables from .env file
environ.Env.read_env(os.path.join(BASE_DIR, ".env"))


TEST = False
STAGING = False
PRODUCTION = False
IS_ONE_OFF_CONTAINER = os.environ.get("CONTAINER", "").startswith("one-off")
SITE_NAME = "acceslibre"
SITE_HOST = "acceslibre.beta.gouv.fr"
SITE_ROOT_URL = f"https://{SITE_HOST}"
SECRET_KEY = env("SECRET_KEY")
SECRET_KEY_FALLBACKS = [key.strip() for key in env("SECRET_KEY_FALLBACKS", default="").split(",") if key.strip()]

USE_DEBUG_TOOLBAR = env("DJANGO_DEBUG_TOOLBAR", default=False)


DATAGOUV_API_KEY = env("DATAGOUV_API_KEY", default=None)
DATAGOUV_DOMAIN = "https://demo.data.gouv.fr"
DATAGOUV_DATASET_ID = "60a528e8b656ce01b4c0c0a6"
# NOTE: to retrieve resources id: https://demo.data.gouv.fr/api/1/datasets/60a528e8b656ce01b4c0c0a6/
DATAGOUV_RESOURCES_ID = "993e8f0f-07fe-4b44-8fba-cca4ce102c0c"
DATAGOUV_RESOURCES_WITH_URL_ID = "93ae96a7-1db7-4cb4-a9f1-6d778370b640"

# Security
SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True


CSP_DEFAULT_SOURCES = [
    SELF,
    "data:",
    "*.mapbox.com",
    "*.gouv.fr",
    "*.incubateur.net",
    "acceslibre.matomo.cloud",
    "*.tile.openstreetmap.org",
    "*.acceslibre.info",
]
CSP_PANORAMAX_SOURCES = [
    "api.panoramax.xyz",
    "panoramax.ign.fr",
    "panoramax-storage-public-fast.s3.gra.perf.cloud.ovh.net",  # panoramax.ign.fr 302-redirects pictures here
    "panoramax.openstreetmap.fr",
    "presets.panoramax.fr",
    "api.iconify.design",
    "raw.githubusercontent.com",
    "nominatim.openstreetmap.org",
]
CONTENT_SECURITY_POLICY = {
    "EXCLUDE_URL_PREFIXES": ["/api", "/admin", "/summernote"],
    "DIRECTIVES": {
        "default-src": CSP_DEFAULT_SOURCES,
        "connect-src": [
            *CSP_DEFAULT_SOURCES,
            *CSP_PANORAMAX_SOURCES,
            "data.geopf.fr",
        ],
        "worker-src": [
            SELF,
            "blob:",  # MapLibre web workers used by the Panoramax viewer
        ],
        "script-src": [
            SELF,
            NONCE,
            "acceslibre.matomo.cloud",
            "stats.beta.gouv.fr",
        ],
        "style-src": [
            SELF,
            NONCE,
        ],
        "style-src-attr": [
            "'unsafe-inline'",  # Panoramax web-viewer templates rely on style attributes
        ],
        "img-src": [
            SELF,
            "data:",  # Leaflet CenterCross plugin
            "*.mapbox.com",
            "*.tile.openstreetmap.org",
            "*.acceslibre.info",
            "data.geopf.fr",
            "*.cartocdn.com",
            "blob:",
            *CSP_PANORAMAX_SOURCES,
        ],
    },
}
# Maps
MAP_SEARCH_RADIUS_KM = 10

MAP_DEFAULT_ZOOM = 6
MAP_DEFAULT_ZOOM_LARGE_CITY = 12
MAP_DEFAULT_ZOOM_STREET = 15
MAP_DEFAULT_ZOOM_HOUSENUMBER = 17

# Mapbox
# NOTE: this is NOT a sensitive information, as this token is exposed on the frontend anyway
MAPBOX_TOKEN = "pk.eyJ1IjoiYWNjZXNsaWJyZSIsImEiOiJjbGVyN2p0cW8wNzBoM3duMThhaGY4cTRtIn0.jEdq_xNlv-oBu_q_UAmkxw"

# Notifications
# Whether we send real email notifications
REAL_USER_NOTIFICATION = False
# number of days to send a ping notification after an erp is created but not published
UNPUBLISHED_ERP_NOTIF_DAYS = 7

# Sentry integration
SENTRY_DSN = env("SENTRY_DSN", default=None)

# Build paths inside the project like this: os.path.join(BASE_DIR, ...)
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Source: https://github.com/chucknorris-io/swear-words/blob/master/fr completed with some plurals
FRENCH_PROFANITY_WORDLIST = os.path.join(BASE_DIR, "erp/provider/french_profanity_wordlist.txt")
# For each user, we ignore the first <NB_PROFANITIES_IGNORED> profanities in free texts, after that,
# the user account is deactivated
NB_PROFANITIES_IGNORED = 1

DEBUG = False

REQUIRE_2FA = True

# Maintenance mode (503 page), driven by the MAINTENANCE_MODE waffle switch.
# The admin and its 2FA login pages stay reachable, otherwise nobody could log in to turn the switch off.
MAINTENANCE_MODE_STATE_BACKEND = "core.maintenance.WaffleSwitchBackend"
MAINTENANCE_MODE_IGNORE_ADMIN_SITE = True
MAINTENANCE_MODE_IGNORE_URLS = (r"^/account/",)

# Static files
STATIC_ROOT = os.path.abspath(os.path.join(BASE_DIR, "staticfiles"))
STATIC_URL = "/static/"
STATICFILES_DIRS = (os.path.join(BASE_DIR, "static"),)

# Messages

MESSAGE_TAGS = {
    message_constants.DEBUG: "debug",
    message_constants.INFO: "info",
    message_constants.SUCCESS: "success",
    message_constants.WARNING: "warning",
    message_constants.ERROR: "danger",
}


INSTALLED_APPS = [
    "admin_auto_filters",
    "import_export",
    "django_admin_listfilter_dropdown",
    "compte.apps.CompteConfig",
    "erp.apps.ErpConfig",
    "stats.apps.StatsConfig",
    "subscription.apps.SubscriptionConfig",
    "contact.apps.ContactConfig",
    "modeltranslation",
    "django_otp",
    "django_otp.plugins.otp_totp",
    "django_otp.plugins.otp_static",
    "two_factor",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.gis",
    "django.contrib.postgres",
    "django.contrib.sitemaps",
    "django.contrib.sites",
    "django.contrib.humanize",
    "corsheaders",
    "logentry_admin",
    "django_better_admin_arrayfield.apps.DjangoBetterAdminArrayfieldConfig",
    "rest_framework",
    "rest_framework_api_key",
    "rest_framework_gis",
    "waffle",
    "reversion",
    "maintenance_mode",
    "django_prose_editor",
    "csp",
]


MIDDLEWARE = [
    "csp.middleware.CSPMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "core.middleware.SentryUserContextMiddleware",
    "django_otp.middleware.OTPMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "waffle.middleware.WaffleMiddleware",
    "stats.middleware.TrackStatsWidget",
    "maintenance_mode.middleware.MaintenanceModeMiddleware",
]


SITE_ID = 1

CORS_ALLOW_HEADERS = (
    *default_headers,
    "X-OriginUrl",
)
CORS_ALLOW_ALL_ORIGINS = True
CORS_URLS_REGEX = r"^/uuid/[^/]+/widget/$"
CORS_ALLOW_CREDENTIALS = False
CORS_PREFLIGHT_MAX_AGE = 86400

# Per-IP rate limits for the same-origin endpoints our own JS calls
FRONT_SEARCH_ERPS_RATE = env.str("FRONT_SEARCH_ERPS_RATE", default="120/m")
FRONT_SEARCH_LOCATIONS_RATE = env.str("FRONT_SEARCH_LOCATIONS_RATE", default="120/m")
FRONT_SEARCH_PAGE_RATE = env.str("FRONT_SEARCH_PAGE_RATE", default="20/m")
FRONT_TRANSLATE_RATE = env.str("FRONT_TRANSLATE_RATE", default="10/m")

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "api.authentication.UserAPIKeyAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 50,
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.UserRateThrottle",
        "rest_framework.throttling.AnonRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "user": "10000/hour",
        "anon": "20/hour",
    },
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
        "api.renderers.GeoJSONRenderer",
        "rest_framework_xml.renderers.XMLRenderer",
        "rest_framework.renderers.BrowsableAPIRenderer",
    ],
}


ROOT_URLCONF = "core.urls"


def expose_site_context(request):
    """Expose generic site related static values to all templates.

    Note: we load these values from django.conf.settings so we can retrieve
    those defined/overriden in env-specific settings module (eg. dev/prod).
    """
    from django.conf import settings

    return {
        "MAP_SEARCH_RADIUS_KM": settings.MAP_SEARCH_RADIUS_KM,
        "SENTRY_DSN": settings.SENTRY_DSN,
        "SITE_NAME": settings.SITE_NAME,
        "SITE_ROOT_URL": settings.SITE_ROOT_URL,
        "STAGING": settings.STAGING or settings.DEBUG,
        "MAP_DEFAULT_ZOOM": settings.MAP_DEFAULT_ZOOM,
        "MAP_DEFAULT_ZOOM_LARGE_CITY": settings.MAP_DEFAULT_ZOOM_LARGE_CITY,
    }


TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [os.path.join(BASE_DIR, "templates")],
        "APP_DIRS": True,
        "OPTIONS": {
            "debug": False,
            "context_processors": [
                "core.settings.expose_site_context",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.template.context_processors.i18n",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "core.wsgi.application"


# Database connection
# see https://docs.djangoproject.com/en/3.0/ref/settings/#databases
# see https://doc.scalingo.com/languages/python/django/start#configure-the-database-access
# see https://pypi.org/project/dj-database-url/ for options management
database_url = os.environ.get("DATABASE_URL", "postgres://access4all:access4all@localhost/access4all")
DATABASES = {
    "default": env.db(),
}
DATABASES["default"]["ENGINE"] = "django.contrib.gis.db.backends.postgis"

# Default field to use for implicit model primary keys
# see https://docs.djangoproject.com/en/3.2/releases/3.2/#customizing-type-of-auto-created-primary-keys
DEFAULT_AUTO_FIELD = "django.db.models.AutoField"

# Password validation
# https://docs.djangoproject.com/en/3.0/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {
            "min_length": 12,
        },
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]

CACHES = {
    "default": env.cache_url("SCALINGO_REDIS_URL"),
}

CELERY_BROKER_URL = CACHES["default"]["LOCATION"]
CELERY_RESULT_BACKEND = CACHES["default"]["LOCATION"]

# Cookie security
CSRF_COOKIE_SECURE = True
CSRF_COOKIE_HTTPONLY = True
SESSION_COOKIE_SECURE = True

# Internationalization
# https://docs.djangoproject.com/en/3.2/topics/i18n/

LANGUAGE_CODE = "fr"
LANGUAGES = [
    ("fr", trans("French")),
    ("en", trans("English")),
]
LOCALE_PATHS = (os.path.join(BASE_DIR, "locale"),)
TIME_ZONE = "Europe/Paris"
DATETIME_FORMAT = "Y-m-d, H:i:s"
USE_I18N = True
USE_L10N = True
USE_TZ = True
DEEPL_AUTH_KEY = env("DEEPL_AUTH_KEY", default=None)
DEEPL_LANGUAGES = {"EN_GB": "en"}
DEEPL_MAPPING = {"en": "EN-GB"}

OUTSCRAPER_API_KEY = env("OUTSCRAPER_API_KEY", default=None)
SCRAPFLY_IO_API_KEY = env("SCRAPFLY_IO_API_KEY", default=None)

BREVO_API_KEY = env("BREVO_API_KEY")
BREVO_API_HOST = env("BREVO_API_HOST", default="https://api.brevo.com/v3")

TRANSFER_EXPIRATION_MINUTES = env.int("TRANSFER_EXPIRATION_MINUTES", default=14 * 24 * 60)
TRANSFER_REMINDER_MINUTES = env.int("TRANSFER_REMINDER_MINUTES", default=7 * 24 * 60)

DEFAULT_EMAIL = "support@acceslibre.beta.gouv.fr"
DEFAULT_FROM_EMAIL = f"L'équipe {SITE_NAME} <{DEFAULT_EMAIL}>"
MANAGERS_EMAIL = "contact@acceslibre.beta.gouv.fr"
EMAIL_FILE_PATH = "/tmp/django_emails"
EMAIL_SUBJECT_PREFIX = f"[{SITE_NAME}]"
EMAIL_USE_LOCALTIME = True

LOGIN_URL = "/compte/login/"
ADMIN_LOGIN_URL = "two_factor:login"
TWO_FACTOR_PATCH_ADMIN = True

LOGOUT_REDIRECT_URL = "/"
LOGIN_REDIRECT_URL = "/"
ACCOUNT_ACTIVATION_DAYS = 7
EMAIL_ACTIVATION_DAYS = 1
REGISTRATION_OPEN = True
REGISTRATION_SALT = "a4a-registration"

AUTHENTICATION_BACKENDS = (
    "django.contrib.auth.backends.ModelBackend",
    "compte.auth.EmailOrUsernameModelBackend",
)

# CSV exports / S3 bucket conf
S3_EXPORT_BUCKET_NAME = env("S3_EXPORT_BUCKET_NAME")
S3_EXPORT_PUBLIC_BUCKET_NAME = env("S3_EXPORT_PUBLIC_BUCKET_NAME")
S3_EXPORT_BUCKET_ENDPOINT_URL = env("S3_EXPORT_BUCKET_ENDPOINT_URL")
S3_EXPORT_DATAGOUV_DAILY_RETENTION_DAYS = 30


# graphviz
GRAPH_MODELS = {
    "all_applications": True,
    "group_models": True,
}

# Usernames blacklist
USERNAME_BLACKLIST = [
    # English/generic
    "anon",
    "anonym",
    "anonymous",
    "abuse",
    "admin",
    "administrator",
    "contact",
    "deleted",
    "error",
    "ftp",
    "hostmaster",
    "info",
    "is",
    "it",
    "list",
    "list-request",
    "mail",
    "majordomo",
    "marketing",
    "mis",
    "press",
    "mail",
    "media",
    "moderator",
    "news",
    "noc",
    "postmaster",
    "reporting",
    "root",
    "sales",
    "security",
    "ssl-admin",
    "ssladmin",
    "ssladministrator",
    "sslwebmaster",
    "security",
    "support",
    "sysadmin",
    "trouble",
    "usenet",
    "uucp",
    "webmaster",
    "www",
    # French
    "abus",
    "aide",
    "administrateur",
    "anonyme",
    "commercial",
    "courriel",
    "email",
    "erreur",
    "information",
    "moderateur",
    "presse",
    "rapport",
    "securite",
    "sécurité",
    "service",
    "signalement",
    "television",
    "tv",
    "vente",
    "webmestre",
]

MIN_NB_ANSWERS_IN_CONTRIB = 3  # 3 + entree_porte_presence

# https://adresse.data.gouv.fr/api-doc/adresse
ADRESSE_DATA_GOUV_SEARCH_TYPE_CITY = "municipality"
ADRESSE_DATA_GOUV_SEARCH_TYPE_HOUSENUMBER = "housenumber"
ADRESSE_DATA_GOUV_SEARCH_TYPE_STREET = "street"
IN_MUNICIPALITY_SEARCH_TYPE = "in_municipality"
IN_DEPARTMENT_SEARCH_TYPE = "department"

MATOMO = {
    "CLOUD": {
        "URL": "https://acceslibre.matomo.cloud/",
        "SITE_ID": 1,
        "TOKEN": env("CLOUD_MATOMO_API_TOKEN", default=None),
    },
    "BETA": {
        "URL": "https://stats.beta.gouv.fr/",
        "SITE_ID": 3,
        "TOKEN": env("BETA_MATOMO_API_TOKEN", default=None),
    },
}

SUMMERNOTE_CONFIG = {
    "summernote": {
        "toolbar": [
            ["style", ["bold", "italic", "underline", "clear"]],
            ["para", ["ul", "ol", "paragraph"]],
            ["insert", ["link"]],
        ],
    },
}

PANORAMAX_OPENED_CITIES = [
    "Lyon",
    "Caen",
    "Strasbourg",
    "Le Havre",
    "Nantes",
    "Toulouse",
    "Montauban",
    "Bayonne",
    "Cherbourg-en-Cotentin",
    "Rouen",
    "Paris",
    "Lille",
    "Saint-Dizier",
    "Vitry-le-François",
    "Grenoble",
    "Pau",
    "Anglet",
    "Orléans",
    "Bordeaux",
    "Angoulême",
    "Lons-le-Saunier",
    "Besançon",
    "Rennes",
    "Brest",
    "Avignon",
    "Montpellier",
    "Orthez",
]

APIDAE_HOST = env("APIDAE_HOST", default="")
APIDAE_API_KEY = env("APIDAE_API_KEY", default="")
APIDAE_PROJECT_ID = env("APIDAE_PROJECT_ID", default="")
