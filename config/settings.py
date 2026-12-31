
"""
Django settings for RetailDesk SL.

Multi-tenant Inventory, Sales and Subscription SaaS
for retail businesses in Sierra Leone.

Environments:
    - development
    - staging
    - production

Production architecture:
    - Vercel
    - PostgreSQL
    - WhiteNoise
    - Local filesystem media storage (development only)
    - Persistent external media storage recommended for production

Cloudinary has been completely removed.
"""

from pathlib import Path
from urllib.parse import urlsplit
import os


import environ


# ============================================================
# 1. BASE CONFIGURATION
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
# 2. ENVIRONMENT
# ============================================================

DEBUG = env.bool("DEBUG", default=False)

ENVIRONMENT = env(
    "ENVIRONMENT",
    default="development" if DEBUG else "production",
).strip().lower()

VALID_ENVIRONMENTS = {
    "development",
    "staging",
    "production",
}

if ENVIRONMENT not in VALID_ENVIRONMENTS:
    raise ValueError(
        f"Invalid ENVIRONMENT: {ENVIRONMENT}. "
        f"Expected one of {sorted(VALID_ENVIRONMENTS)}."
    )

IS_DEVELOPMENT = ENVIRONMENT == "development"
IS_STAGING = ENVIRONMENT == "staging"
IS_PRODUCTION = ENVIRONMENT == "production"

IS_VERCEL = bool(os.getenv("VERCEL"))

if IS_PRODUCTION and DEBUG:
    raise RuntimeError(
        "DEBUG must be False in production."
    )


# ============================================================
# 3. SECRET KEY
# ============================================================

SECRET_KEY = env(
    "SECRET_KEY",
    default="",
).strip()

if not SECRET_KEY:

    if IS_PRODUCTION:
        raise RuntimeError(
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
        raise RuntimeError(
            "Production SECRET_KEY must be at least "
            "50 characters and sufficiently random."
        )


# ============================================================
# 4. HOSTNAME UTILITIES
# ============================================================

def normalize_hostname(value):
    """
    Normalize hostnames for ALLOWED_HOSTS.

    Accepts:
        example.com
        https://example.com
        example.com:443
        https://example.com/path

    Returns:
        example.com
    """

    value = (value or "").strip()

    if not value:
        return ""

    if "://" not in value:
        value = f"//{value}"

    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname or ""
    except ValueError:
        return ""

    return hostname.lower().rstrip(".")


def normalize_origin(value):
    """
    Normalize a trusted HTTP origin.

    Only HTTP and HTTPS origins are accepted.
    """

    value = (value or "").strip()

    if not value:
        return ""

    try:
        parsed = urlsplit(value)

        if parsed.scheme not in {"http", "https"}:
            return ""

        if not parsed.netloc or not parsed.hostname:
            return ""

        return f"{parsed.scheme}://{parsed.netloc}".rstrip("/")

    except ValueError:
        return ""


# ============================================================
# 5. ALLOWED HOSTS
# ============================================================

ALLOWED_HOSTS = []

configured_hosts = env.list(
    "ALLOWED_HOSTS",
    default=[],
)

for host in configured_hosts:

    hostname = normalize_hostname(host)

    if hostname and hostname not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(hostname)


# Automatically detect Vercel deployment domains.

VERCEL_HOST_VARIABLES = (
    "VERCEL_URL",
    "VERCEL_BRANCH_URL",
    "VERCEL_PROJECT_PRODUCTION_URL",
)

for variable in VERCEL_HOST_VARIABLES:

    hostname = normalize_hostname(
        os.getenv(variable, "")
    )

    if hostname and hostname not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(hostname)


# Stable RetailDesk SL production domain.

PRODUCTION_DOMAIN = normalize_hostname(
    env(
        "PRODUCTION_DOMAIN",
        default="retail-desk-sl.vercel.app",
    )
)

if (
    PRODUCTION_DOMAIN
    and PRODUCTION_DOMAIN not in ALLOWED_HOSTS
):
    ALLOWED_HOSTS.append(PRODUCTION_DOMAIN)


# Local development hosts.

if IS_DEVELOPMENT:

    for hostname in (
        "localhost",
        "127.0.0.1",
        "[::1]",
    ):

        hostname = normalize_hostname(hostname)

        if hostname and hostname not in ALLOWED_HOSTS:
            ALLOWED_HOSTS.append(hostname)


# Never allow an empty host configuration in production.

if IS_PRODUCTION and not ALLOWED_HOSTS:
    raise RuntimeError(
        "ALLOWED_HOSTS must contain at least one "
        "valid production hostname."
    )


# ============================================================
# 6. CSRF TRUSTED ORIGINS
# ============================================================

CSRF_TRUSTED_ORIGINS = []

configured_origins = env.list(
    "CSRF_TRUSTED_ORIGINS",
    default=[],
)

for origin in configured_origins:

    normalized = normalize_origin(origin)

    if normalized and normalized not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(normalized)


# Stable production domain.

if PRODUCTION_DOMAIN:

    production_origin = (
        f"https://{PRODUCTION_DOMAIN}"
    )

    if production_origin not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(production_origin)


# Vercel deployment origins.

for variable in VERCEL_HOST_VARIABLES:

    hostname = normalize_hostname(
        os.getenv(variable, "")
    )

    if hostname:

        origin = f"https://{hostname}"

        if origin not in CSRF_TRUSTED_ORIGINS:
            CSRF_TRUSTED_ORIGINS.append(origin)


# Local development origins.

if IS_DEVELOPMENT:

    for origin in (
        "http://localhost",
        "http://127.0.0.1",
    ):

        if origin not in CSRF_TRUSTED_ORIGINS:
            CSRF_TRUSTED_ORIGINS.append(origin)


CSRF_TRUSTED_ORIGINS = list(
    dict.fromkeys(CSRF_TRUSTED_ORIGINS)
)


# ============================================================
# 7. HTTPS AND REVERSE PROXY
# ============================================================

# Vercel terminates HTTPS before forwarding requests.
# Only trust forwarded protocol headers when using Vercel
# or another explicitly trusted reverse proxy.

TRUST_PROXY_SSL = (
    IS_VERCEL
    or env.bool(
        "SECURE_PROXY_SSL_HEADER_ENABLED",
        default=False,
    )
)

if TRUST_PROXY_SSL:

    SECURE_PROXY_SSL_HEADER = (
        "HTTP_X_FORWARDED_PROTO",
        "https",
    )


# HTTPS redirection is enabled by default in production.
# Local development remains HTTP-compatible.

SECURE_SSL_REDIRECT = env.bool(
    "SECURE_SSL_REDIRECT",
    default=IS_PRODUCTION,
)


# Never trust arbitrary forwarded host headers.

USE_X_FORWARDED_HOST = False

USE_X_FORWARDED_PORT = False


# ============================================================
# 8. SECURITY HEADERS
# ============================================================

SECURE_CONTENT_TYPE_NOSNIFF = True

SECURE_REFERRER_POLICY = (
    "strict-origin-when-cross-origin"
)

X_FRAME_OPTIONS = "DENY"


# ============================================================
# 9. SECURE COOKIES
# ============================================================

SECURE_COOKIES = env.bool(
    "SECURE_COOKIES",
    default=IS_PRODUCTION,
)

SESSION_COOKIE_SECURE = SECURE_COOKIES

CSRF_COOKIE_SECURE = SECURE_COOKIES

SESSION_COOKIE_HTTPONLY = True

CSRF_COOKIE_HTTPONLY = False

SESSION_COOKIE_SAMESITE = "Lax"

CSRF_COOKIE_SAMESITE = "Lax"


# ============================================================
# 10. HTTP STRICT TRANSPORT SECURITY
# ============================================================

SECURE_HSTS_SECONDS = (
    env.int(
        "SECURE_HSTS_SECONDS",
        default=31536000,
    )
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
    and SECURE_HSTS_SECONDS >= 31536000
    and SECURE_HSTS_INCLUDE_SUBDOMAINS
    and env.bool(
        "SECURE_HSTS_PRELOAD",
        default=False,
    )
)


# ============================================================
# 11. APPLICATIONS
# ============================================================

INSTALLED_APPS = [

    # Django applications
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",

    # Third-party applications
    "rest_framework",
    "mptt",

    # RetailDesk SL applications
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
# 12. MIDDLEWARE
# ============================================================

MIDDLEWARE = [

    "django.middleware.security.SecurityMiddleware",

    # WhiteNoise must immediately follow SecurityMiddleware.
    "whitenoise.middleware.WhiteNoiseMiddleware",

    "django.contrib.sessions.middleware.SessionMiddleware",

    "django.middleware.common.CommonMiddleware",

    "django.middleware.csrf.CsrfViewMiddleware",

    "django.contrib.auth.middleware.AuthenticationMiddleware",

    # RetailDesk multi-tenant middleware.
    "stores.middleware.StoreContextMiddleware",

    # Subscription access control.
    "stores.middleware.SubscriptionGateMiddleware",

    "django.contrib.messages.middleware.MessageMiddleware",

    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]


# ============================================================
# 13. URL CONFIGURATION
# ============================================================

ROOT_URLCONF = "config.urls"

WSGI_APPLICATION = "config.wsgi.application"

ASGI_APPLICATION = "config.asgi.application"


# ============================================================
# 14. TEMPLATES
# ============================================================

TEMPLATES = [

    {
        "BACKEND": (
            "django.template.backends.django.DjangoTemplates"
        ),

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
# 15. DATABASE
# ============================================================

DATABASE_URL = env(
    "DATABASE_URL",
    default="",
).strip()

if DATABASE_URL:

    DATABASES = {
        "default": env.db("DATABASE_URL"),
    }

    # Serverless connection management.

    DEFAULT_CONN_MAX_AGE = (
        0 if IS_VERCEL else 60
    )

    DATABASES["default"]["CONN_MAX_AGE"] = env.int(
        "DB_CONN_MAX_AGE",
        default=DEFAULT_CONN_MAX_AGE,
    )

    DATABASES["default"]["CONN_HEALTH_CHECKS"] = True

    # PostgreSQL production SSL.

    if (
        DATABASES["default"]["ENGINE"]
        == "django.db.backends.postgresql"
    ):

        DATABASES["default"].setdefault(
            "OPTIONS",
            {},
        )

        if IS_PRODUCTION:

            DATABASES["default"]["OPTIONS"].setdefault(
                "sslmode",
                env(
                    "DB_SSLMODE",
                    default="require",
                ),
            )

else:

    if IS_PRODUCTION:

        raise RuntimeError(
            "DATABASE_URL must be configured in production. "
            "Use persistent PostgreSQL."
        )

    DATABASES = {

        "default": {

            "ENGINE": "django.db.backends.sqlite3",

            "NAME": BASE_DIR / "db.sqlite3",
        },
    }


# ============================================================
# 16. CUSTOM USER MODEL
# ============================================================

AUTH_USER_MODEL = "accounts.User"


# ============================================================
# 17. PASSWORD VALIDATION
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
# 18. INTERNATIONALIZATION
# ============================================================

LANGUAGE_CODE = "en-us"

TIME_ZONE = "Africa/Freetown"

USE_I18N = True

USE_TZ = True


# ============================================================
# 19. STATIC FILES
# ============================================================

STATIC_URL = "/static/"

STATIC_ROOT = BASE_DIR / "staticfiles"

PROJECT_STATIC_DIR = BASE_DIR / "static"

STATICFILES_DIRS = (
    [PROJECT_STATIC_DIR]
    if PROJECT_STATIC_DIR.is_dir()
    else []
)


# WhiteNoise settings.

WHITENOISE_USE_FINDERS = DEBUG

WHITENOISE_AUTOREFRESH = DEBUG

WHITENOISE_MAX_AGE = (
    31536000 if IS_PRODUCTION else 0
)

# Keep manifest handling outside STORAGES OPTIONS.
# This is a WhiteNoise setting, not a FileSystemStorage option.

WHITENOISE_MANIFEST_STRICT = False


# ============================================================
# 20. LOCAL MEDIA FILES
# ============================================================

MEDIA_URL = "/media/"

MEDIA_ROOT = BASE_DIR / "media"


# ============================================================
# 21. STORAGE BACKENDS
# ============================================================

STORAGES = {

    # Uploaded files.
    "default": {

        "BACKEND": (
            "django.core.files.storage.FileSystemStorage"
        ),
    },

    # Collected static files.
    "staticfiles": {

        "BACKEND": (
            "whitenoise.storage."
            "CompressedManifestStaticFilesStorage"
        ),
    },
}


# ============================================================
# 22. DEFAULT PRIMARY KEY
# ============================================================

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# ============================================================
# 23. AUTHENTICATION AND REDIRECTS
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
# 24. SUBSCRIPTIONS
# ============================================================

REQUIRE_FIRST_PAYMENT_BEFORE_USE = env.bool(
    "REQUIRE_FIRST_PAYMENT_BEFORE_USE",
    default=True,
)


# ============================================================
# 25. DJANGO REST FRAMEWORK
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
# 26. SESSION CONFIGURATION
# ============================================================

SESSION_ENGINE = (
    "django.contrib.sessions.backends.db"
)

SESSION_SAVE_EVERY_REQUEST = False

SESSION_COOKIE_AGE = 60 * 60 * 24 * 7

SESSION_EXPIRE_AT_BROWSER_CLOSE = False


# ============================================================
# 27. EMAIL CONFIGURATION
# ============================================================

EMAIL_BACKEND = env(
    "EMAIL_BACKEND",
    default=(
        "django.core.mail.backends.console.EmailBackend"
        if DEBUG
        else "django.core.mail.backends.smtp.EmailBackend"
    ),
)

EMAIL_HOST = env(
    "EMAIL_HOST",
    default="",
)

EMAIL_PORT = env.int(
    "EMAIL_PORT",
    default=587,
)

EMAIL_HOST_USER = env(
    "EMAIL_HOST_USER",
    default="",
)

EMAIL_HOST_PASSWORD = env(
    "EMAIL_HOST_PASSWORD",
    default="",
)

EMAIL_USE_TLS = env.bool(
    "EMAIL_USE_TLS",
    default=True,
)

EMAIL_USE_SSL = env.bool(
    "EMAIL_USE_SSL",
    default=False,
)

if EMAIL_USE_TLS and EMAIL_USE_SSL:

    raise ValueError(
        "EMAIL_USE_TLS and EMAIL_USE_SSL cannot both be True."
    )

EMAIL_TIMEOUT = env.int(
    "EMAIL_TIMEOUT",
    default=20,
)

DEFAULT_FROM_EMAIL = env(
    "DEFAULT_FROM_EMAIL",
    default="RetailDesk SL <noreply@example.com>",
)

SERVER_EMAIL = env(
    "SERVER_EMAIL",
    default=DEFAULT_FROM_EMAIL,
)


# ============================================================
# 28. LOGGING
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
# 29. RETAILDESK SL DEFAULTS
# ============================================================

# Default currency.
# Individual stores may override their currency settings.

DEFAULT_CURRENCY_CODE = env(
    "DEFAULT_CURRENCY_CODE",
    default="SLE",
)

DEFAULT_CURRENCY_SYMBOL = env(
    "DEFAULT_CURRENCY_SYMBOL",
    default="NLe",
)

# Monetary calculations must use DecimalField.
# Never use floating-point arithmetic for money.
#
# Store-specific configuration should determine:
#
#   - Currency code and symbol
#   - Receipt formatting
#   - Tax settings
#   - Stock valuation
#   - Sales reporting
#   - Subscription pricing
