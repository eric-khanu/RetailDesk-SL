from pathlib import Path
from urllib.parse import urlsplit
import os

import environ


# ============================================================
# BASE CONFIGURATION
# ============================================================

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env(
    DEBUG=(bool, False),
    REQUIRE_FIRST_PAYMENT_BEFORE_USE=(bool, True),
    SECURE_SSL_REDIRECT=(bool, False),
    SECURE_PROXY_SSL_HEADER_ENABLED=(bool, False),
    SECURE_HSTS_SECONDS=(int, 0),
)

ENV_FILE = BASE_DIR / ".env"

if ENV_FILE.is_file():
    environ.Env.read_env(str(ENV_FILE))


# ============================================================
# ENVIRONMENT
# ============================================================

DEBUG = env.bool("DEBUG", default=False)

ENVIRONMENT = env(
    "ENVIRONMENT",
    default="development" if DEBUG else "production",
).lower()

IS_PRODUCTION = not DEBUG
IS_VERCEL = bool(os.getenv("VERCEL"))


# ============================================================
# ALLOWED HOSTS
# ============================================================

def normalize_hostname(value: str | None) -> str:
    """
    Normalize a hostname from either a domain or URL.

    Examples:
        https://example.com/path -> example.com
        example.com:8000         -> example.com:8000
        .vercel.app              -> .vercel.app

    Wildcard hosts (leading dot) cannot carry a port in Django's
    ALLOWED_HOSTS, so a wildcard with a port is rejected.
    """
    value = (value or "").strip().lower()

    if not value:
        return ""

    wildcard = value.startswith(".")
    candidate = value[1:] if wildcard else value

    if "://" not in candidate:
        candidate = f"//{candidate}"

    try:
        parts = urlsplit(candidate)
        hostname = parts.hostname
        port = parts.port
    except ValueError:
        return ""

    if not hostname:
        return ""

    hostname = hostname.strip().lower().rstrip(".")

    if not hostname:
        return ""

    if wildcard:
        # Django's wildcard notation does not support ports.
        return f".{hostname}"

    return f"{hostname}:{port}" if port else hostname


def unique_hosts(hosts):
    """Normalize and deduplicate hostnames while preserving order."""
    result = []

    for host in hosts:
        normalized = normalize_hostname(host)

        if normalized and normalized not in result:
            result.append(normalized)

    return result


# Environment-configured hosts
configured_hosts = os.getenv("ALLOWED_HOSTS", "").split(",")
ALLOWED_HOSTS = unique_hosts(configured_hosts)

# Vercel deployment hostnames
VERCEL_HOST_VARIABLES = (
    "VERCEL_URL",
    "VERCEL_BRANCH_URL",
    "VERCEL_PROJECT_PRODUCTION_URL",
)

for variable in VERCEL_HOST_VARIABLES:
    hostname = normalize_hostname(os.getenv(variable))

    if hostname and hostname not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(hostname)

# Stable production domain
PRODUCTION_HOST = env(
    "PRODUCTION_HOST",
    default="retail-desk-sl.vercel.app",
)

if PRODUCTION_HOST not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(PRODUCTION_HOST)

# Local development hosts
if DEBUG:
    ALLOWED_HOSTS = unique_hosts([
        *ALLOWED_HOSTS,
        "localhost",
        "127.0.0.1",
        "localhost:8000",
        "127.0.0.1:8000",
    ])

# Vercel preview deployments.
# NOTE: The wildcard is intentionally NOT added here. Vercel forwards the
# deployment URL via VERCEL_URL / VERCEL_BRANCH_URL, which are added above.
# A broad ".vercel.app" wildcard would accept any Vercel-hosted app's Host
# header and enables host-header poisoning if request.get_host() is ever
# used to build absolute URLs.
if IS_VERCEL:
    pass  # Deployment-specific hosts are already added above.

ALLOWED_HOSTS = unique_hosts(ALLOWED_HOSTS)

if IS_PRODUCTION and not ALLOWED_HOSTS:
    raise ValueError("ALLOWED_HOSTS must be configured in production.")


# ============================================================
# SECRET KEY
# ============================================================

SECRET_KEY = env("SECRET_KEY", default="")

if not SECRET_KEY:
    if IS_PRODUCTION:
        raise ValueError(
            "SECRET_KEY must be configured in production."
        )

    SECRET_KEY = (
        "local-development-key-do-not-use-in-production-"
        "retaildesk-sl-project"
    )

if IS_PRODUCTION:
    if (
        len(SECRET_KEY) < 50
        or len(set(SECRET_KEY)) < 20
        or SECRET_KEY.startswith("django-insecure-")
        or SECRET_KEY.strip() != SECRET_KEY
    ):
        raise ValueError(
            "Production SECRET_KEY must contain at least 50 characters, "
            "sufficient randomness (≥20 distinct characters), no leading/"
            "trailing whitespace, and must not be a django-insecure- default."
        )


# ============================================================
# HOST AND CSRF CONFIGURATION
# ============================================================

_csrf_env = [
    origin.strip()
    for origin in os.getenv("CSRF_TRUSTED_ORIGINS", "").split(",")
    if origin.strip()
]

_csrf_defaults = [
    f"https://{PRODUCTION_HOST}",
    "https://*.vercel.app",
]

CSRF_TRUSTED_ORIGINS = list(dict.fromkeys(_csrf_env + _csrf_defaults))


# ============================================================
# HTTPS AND SECURITY
# ============================================================

# Vercel terminates HTTPS before forwarding requests to Django.
# Trust its forwarded protocol header when running on Vercel.
if IS_VERCEL or env.bool("SECURE_PROXY_SSL_HEADER_ENABLED", default=False):
    SECURE_PROXY_SSL_HEADER = (
        "HTTP_X_FORWARDED_PROTO",
        "https",
    )
elif IS_PRODUCTION and env.bool("SECURE_SSL_REDIRECT", default=True):
    raise ValueError(
        "Production SECURE_SSL_REDIRECT requires "
        "SECURE_PROXY_SSL_HEADER_ENABLED=True or VERCEL=1 to avoid "
        "an infinite redirect loop behind a TLS-terminating proxy."
    )

if env.bool("USE_X_FORWARDED_HOST", default=False):
    USE_X_FORWARDED_HOST = True

SECURE_SSL_REDIRECT = env.bool(
    "SECURE_SSL_REDIRECT",
    default=IS_PRODUCTION,
)

SESSION_COOKIE_SECURE = IS_PRODUCTION
CSRF_COOKIE_SECURE = IS_PRODUCTION

SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = False

SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"

SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"

X_FRAME_OPTIONS = "DENY"

SECURE_HSTS_SECONDS = (
    env.int("SECURE_HSTS_SECONDS", default=31536000)
    if IS_PRODUCTION
    else 0
)

SECURE_HSTS_INCLUDE_SUBDOMAINS = (
    IS_PRODUCTION
    and SECURE_HSTS_SECONDS > 0
    and env.bool(
        "SECURE_HSTS_INCLUDE_SUBDOMAINS",
        default=False,
    )
)

SECURE_HSTS_PRELOAD = (
    IS_PRODUCTION
    and SECURE_HSTS_INCLUDE_SUBDOMAINS
    and SECURE_HSTS_SECONDS >= 31536000
    and env.bool("SECURE_HSTS_PRELOAD", default=False)
)

SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
SECURE_CROSS_ORIGIN_RESOURCE_POLICY = "same-origin"


# ============================================================
# APPLICATIONS
# ============================================================

CLOUDINARY_URL = env(
    "CLOUDINARY_URL",
    default="",
).strip()

if CLOUDINARY_URL:
    os.environ["CLOUDINARY_URL"] = CLOUDINARY_URL

INSTALLED_APPS = [
    # Django
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",

    # Third-party
    "rest_framework",
    "mptt",

    # RetailDesk SL
    "accounts",
    "stores",
    "inventory",
    "sales",
    "subscriptions",
    "reports",
    "console",
    "core",
]

if CLOUDINARY_URL:
    INSTALLED_APPS += [
        "cloudinary_storage",
        "cloudinary",
    ]


# ============================================================
# MIDDLEWARE
# ============================================================

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",

    # WhiteNoise must be directly after SecurityMiddleware.
    "whitenoise.middleware.WhiteNoiseMiddleware",

    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",

    # Store and subscription context
    "stores.middleware.StoreContextMiddleware",
    "stores.middleware.SubscriptionGateMiddleware",

    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]


# ============================================================
# URLS AND APPLICATION ENTRY POINTS
# ============================================================

ROOT_URLCONF = "config.urls"

WSGI_APPLICATION = "config.wsgi.application"

ASGI_APPLICATION = "config.asgi.application"


# ============================================================
# TEMPLATES
# ============================================================

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [
            BASE_DIR / "templates",
        ],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]


# ============================================================
# DATABASE
# ============================================================

DATABASE_URL = env("DATABASE_URL", default="").strip()

if DATABASE_URL:
    DATABASES = {
        "default": env.db("DATABASE_URL"),
    }

    # Serverless (Vercel) functions are short-lived and scale horizontally;
    # persistent DB connections exhaust the server's connection limit.
    default_conn_age = 0 if (IS_VERCEL or not IS_PRODUCTION) else 60

    DATABASES["default"]["CONN_MAX_AGE"] = env.int(
        "DB_CONN_MAX_AGE",
        default=default_conn_age,
    )

    DATABASES["default"]["CONN_HEALTH_CHECKS"] = True

    if (
        DATABASES["default"]["ENGINE"]
        == "django.db.backends.postgresql"
    ):
        DATABASES["default"].setdefault("OPTIONS", {})

        if IS_PRODUCTION:
            DATABASES["default"]["OPTIONS"].setdefault(
                "sslmode",
                env("DB_SSLMODE", default="require"),
            )

else:
    if IS_PRODUCTION:
        raise ValueError(
            "DATABASE_URL must be configured in production. "
            "Use a persistent PostgreSQL database."
        )

    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        },
    }


# ============================================================
# CUSTOM USER MODEL
# ============================================================

AUTH_USER_MODEL = "accounts.User"


# ============================================================
# PASSWORD VALIDATION
# ============================================================

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "UserAttributeSimilarityValidator"
        ),
    },
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "MinimumLengthValidator"
        ),
        "OPTIONS": {
            "min_length": 10,
        },
    },
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "CommonPasswordValidator"
        ),
    },
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "NumericPasswordValidator"
        ),
    },
]


# ============================================================
# INTERNATIONALIZATION
# ============================================================

LANGUAGE_CODE = "en-us"

TIME_ZONE = "Africa/Freetown"

USE_I18N = True
USE_TZ = True


# ============================================================
# STATIC FILES — DJANGO + WHITENOISE + VERCEL
# ============================================================

STATIC_URL = "/static/"

# Vercel static builder publishes this directory.
STATIC_ROOT = BASE_DIR / "staticfiles_build" / "static"

# Project-level static assets.
PROJECT_STATIC_DIR = BASE_DIR / "static"

STATICFILES_DIRS = (
    [PROJECT_STATIC_DIR]
    if PROJECT_STATIC_DIR.is_dir()
    else []
)

# WhiteNoise configuration.
# In DEBUG, serve via finders so collectstatic is not required locally.
WHITENOISE_USE_FINDERS = DEBUG
WHITENOISE_AUTOREFRESH = DEBUG

# Avoid production errors when a manifest entry is missing.
WHITENOISE_MANIFEST_STRICT = False

# Cache hashed static assets for one year in production.
WHITENOISE_MAX_AGE = 31536000 if IS_PRODUCTION else 0


# ============================================================
# MEDIA FILES — CLOUDINARY / LOCAL STORAGE
# ============================================================

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"


# ============================================================
# DJANGO STORAGE BACKENDS
# ============================================================

STORAGES = {
    "default": {
        "BACKEND": (
            "cloudinary_storage.storage.MediaCloudinaryStorage"
            if CLOUDINARY_URL
            else "django.core.files.storage.FileSystemStorage"
        ),
    },

    "staticfiles": {
        "BACKEND": (
            "whitenoise.storage.CompressedManifestStaticFilesStorage"
        ),
    },
}


# ============================================================
# DEFAULT PRIMARY KEY
# ============================================================

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# ============================================================
# AUTHENTICATION AND REDIRECTS
# ============================================================

LOGIN_URL = env(
    "LOGIN_URL",
    default="accounts:login",
)

LOGIN_REDIRECT_URL = env(
    "LOGIN_REDIRECT_URL",
    default="core:dashboard",
)

LOGOUT_REDIRECT_URL = env(
    "LOGOUT_REDIRECT_URL",
    default="accounts:login",
)


# ============================================================
# SUBSCRIPTION CONFIGURATION
# ============================================================

REQUIRE_FIRST_PAYMENT_BEFORE_USE = env.bool(
    "REQUIRE_FIRST_PAYMENT_BEFORE_USE",
    default=True,
)


# ============================================================
# DJANGO REST FRAMEWORK
# ============================================================

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],

    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],

    "DEFAULT_PAGINATION_CLASS": (
        "rest_framework.pagination.PageNumberPagination"
    ),

    "PAGE_SIZE": 25,

    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],

    # Raised from 300/hour to accommodate POS/autosave traffic.
    "DEFAULT_THROTTLE_RATES": {
        "anon": env("THROTTLE_ANON", default="60/hour"),
        "user": env("THROTTLE_USER", default="6000/hour"),
    },
}


# ============================================================
# SESSION CONFIGURATION
# ============================================================

SESSION_ENGINE = "django.contrib.sessions.backends.db"

SESSION_SAVE_EVERY_REQUEST = False

SESSION_COOKIE_AGE = 60 * 60 * 24 * 7

SESSION_EXPIRE_AT_BROWSER_CLOSE = False


# ============================================================
# EMAIL CONFIGURATION
# ============================================================

EMAIL_BACKEND = env(
    "EMAIL_BACKEND",
    default=(
        "django.core.mail.backends.console.EmailBackend"
        if DEBUG
        else "django.core.mail.backends.smtp.EmailBackend"
    ),
)

EMAIL_HOST = env("EMAIL_HOST", default="")

EMAIL_PORT = env.int("EMAIL_PORT", default=587)

EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")

EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")

EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)

EMAIL_USE_SSL = env.bool("EMAIL_USE_SSL", default=False)

if EMAIL_USE_TLS and EMAIL_USE_SSL:
    raise ValueError(
        "EMAIL_USE_TLS and EMAIL_USE_SSL cannot both be True."
    )

EMAIL_TIMEOUT = env.int("EMAIL_TIMEOUT", default=20)

DEFAULT_FROM_EMAIL = env(
    "DEFAULT_FROM_EMAIL",
    default="RetailDesk SL <noreply@example.com>",
)

SERVER_EMAIL = env(
    "SERVER_EMAIL",
    default=DEFAULT_FROM_EMAIL,
)

# Fail fast: SMTP backend with no host fails at runtime.
if (
    IS_PRODUCTION
    and EMAIL_BACKEND.endswith("smtp.EmailBackend")
    and not EMAIL_HOST
):
    raise ValueError(
        "EMAIL_HOST must be set when using the SMTP email backend "
        "in production."
    )


# ============================================================
# LOGGING
# ============================================================

LOG_LEVEL = env(
    "LOG_LEVEL",
    default="INFO" if DEBUG else "WARNING",
).upper()

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,

    "formatters": {
        "verbose": {
            "format": (
                "{levelname} {asctime} "
                "{name} {message}"
            ),
            "style": "{",
        },
    },

    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
    },

    "root": {
        "handlers": ["console"],
        "level": LOG_LEVEL,
    },

    "loggers": {
        "django": {
            "handlers": ["console"],
            "level": LOG_LEVEL,
            "propagate": False,
        },

        "django.request": {
            "handlers": ["console"],
            "level": "ERROR",
            "propagate": False,
        },

        "django.security": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },

        "django.db.backends": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },
    },
}


# ============================================================
# RETAILDESK SL APPLICATION DEFAULTS
# ============================================================

# Currency is configured per store and subscription plan.
#
# Default currency code: SLE
# Default display symbol: NLe
#
# Never hardcode currency in sales calculations.
# Use DecimalField for monetary values.
#
# Store-level configuration determines:
# - Currency code and symbol
# - Receipt formatting
# - Tax settings
# - Stock valuation settings