
from pathlib import Path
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

# ---------------------------------------------------------------------
# ALLOWED HOSTS
# ---------------------------------------------------------------------

def normalize_hostname(value):
    value = (value or "").strip().lower()

    if not value:
        return ""

    value = value.replace("https://", "").replace("http://", "")
    value = value.split("/")[0]
    value = value.split(":")[0]

    return value


ALLOWED_HOSTS = [
    normalize_hostname(host)
    for host in os.getenv("ALLOWED_HOSTS", "").split(",")
    if normalize_hostname(host)
]

# Vercel deployment hostnames
for variable in (
    "VERCEL_URL",
    "VERCEL_BRANCH_URL",
    "VERCEL_PROJECT_PRODUCTION_URL",
):
    hostname = normalize_hostname(os.getenv(variable))

    if hostname and hostname not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(hostname)

# Stable production domain
if "retail-desk-sl.vercel.app" not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append("retail-desk-sl.vercel.app")

# Local development
if DEBUG:
    ALLOWED_HOSTS.extend(["localhost", "127.0.0.1"])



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
        or len(set(SECRET_KEY)) < 5
        or SECRET_KEY.startswith("django-insecure-")
    ):
        raise ValueError(
            "Production SECRET_KEY must contain at least "
            "50 characters and sufficient randomness."
        )


# ============================================================
# HOST AND CSRF CONFIGURATION
# ============================================================

CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.getenv("CSRF_TRUSTED_ORIGINS", "").split(",")
    if origin.strip()
]

CSRF_TRUSTED_ORIGINS.extend([
    "https://retail-desk-sl.vercel.app",
    "https://*.vercel.app",
])

CSRF_TRUSTED_ORIGINS = list(set(CSRF_TRUSTED_ORIGINS))


# ============================================================
# HTTPS AND SECURITY
# ============================================================

# Vercel terminates HTTPS before forwarding requests to Django.
# Trust its forwarded protocol header when running on Vercel.
if os.getenv("VERCEL"):
    SECURE_PROXY_SSL_HEADER = (
        "HTTP_X_FORWARDED_PROTO",
        "https",
    )
elif env.bool("SECURE_PROXY_SSL_HEADER_ENABLED", default=False):
    SECURE_PROXY_SSL_HEADER = (
        "HTTP_X_FORWARDED_PROTO",
        "https",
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
    env.int("SECURE_HSTS_SECONDS", default=0)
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
    and SECURE_HSTS_SECONDS > 0
    and env.bool(
        "SECURE_HSTS_PRELOAD",
        default=False,
    )
)

SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"


# ============================================================
# APPLICATIONS
# ============================================================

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
    "cloudinary_storage",
    "cloudinary",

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

    DATABASES["default"]["CONN_MAX_AGE"] = env.int(
        "DB_CONN_MAX_AGE",
        default=60 if IS_PRODUCTION else 0,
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
WHITENOISE_USE_FINDERS = DEBUG
WHITENOISE_AUTOREFRESH = DEBUG

# Avoid production errors when a manifest entry is missing.
WHITENOISE_MANIFEST_STRICT = False

# Cache static assets.
WHITENOISE_MAX_AGE = 31536000 if IS_PRODUCTION else 0


# ============================================================
# MEDIA FILES — CLOUDINARY / LOCAL STORAGE
# ============================================================

CLOUDINARY_URL = env(
    "CLOUDINARY_URL",
    default="",
).strip()

if CLOUDINARY_URL:
    os.environ["CLOUDINARY_URL"] = CLOUDINARY_URL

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

    "DEFAULT_THROTTLE_RATES": {
        "anon": "30/hour",
        "user": "300/hour",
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
