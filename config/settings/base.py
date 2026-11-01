"""Settings shared by every environment.

Environment-specific values come from ``config.settings.env``; the dev, test
and prod modules import everything from here and override what differs.
"""

from decimal import Decimal
from typing import Any

from django.utils.translation import gettext_lazy as _

from config.settings.env import BASE_DIR, load_env_settings

env = load_env_settings()

SECRET_KEY = env.secret_key.get_secret_value()
# Read by apps.common.fields.EncryptedTextField. Django hides settings whose names
# contain "KEY" on debug error pages.
FIELD_ENCRYPTION_KEYS = [key.get_secret_value() for key in env.field_encryption_keys]
DEBUG = False
ALLOWED_HOSTS = env.allowed_hosts
CSRF_TRUSTED_ORIGINS = env.csrf_trusted_origins

# Application definition

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # ShopBase apps (more are added as each feature is built)
    "apps.common",
    "apps.accounts",
    "apps.catalog",
    "apps.inventory",
    "apps.cart",
    "apps.orders",
    "apps.shipping",
    "apps.payments",
    "apps.imports",
    "apps.reports",
]

MIDDLEWARE = [
    # First, so that every later middleware's log lines (and its responses) carry the ID.
    "apps.common.middleware.RequestIdMiddleware",
    "django.middleware.security.SecurityMiddleware",
    # WhiteNoise serves static files from the app container (decision D16).
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    # Picks the language: Django's language cookie (set from the customer's profile at
    # login and by the language switcher), then the browser's Accept-Language, then
    # LANGUAGE_CODE. After the session middleware and before CommonMiddleware, as Django
    # requires.
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    # Needs the session, so it comes after SessionMiddleware.
    "apps.common.middleware.TimezoneMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.cart.context_processors.cart",
            ],
        },
    },
]

# Database: PostgreSQL only (also in tests, because locking behaviour matters).

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env.postgres_db,
        "USER": env.postgres_user,
        "PASSWORD": env.postgres_password.get_secret_value(),
        "HOST": env.postgres_host,
        "PORT": env.postgres_port,
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Authentication (decision D2: custom user model from the first migration)

AUTH_USER_MODEL = "accounts.User"

# ModelBackend plus brute-force protection (apps/accounts/throttle.py): after
# LOGIN_FAILURE_LIMIT failed attempts for one email within LOGIN_LOCKOUT_MINUTES, its
# password is not checked until the window has passed. Covers the admin login too.
AUTHENTICATION_BACKENDS = ["apps.accounts.backends.ThrottledModelBackend"]
LOGIN_FAILURE_LIMIT = 5
LOGIN_LOCKOUT_MINUTES = 15

# Argon2 is the only hasher: this is a new project, so there are no legacy hashes.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.Argon2PasswordHasher"]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# URL names (resolved lazily by Django), so the paths are defined only in apps/accounts/urls.py.
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "accounts:account"
LOGOUT_REDIRECT_URL = "accounts:login"

# Internationalization and time. UI languages: English and Ukrainian (decision D15).
# English is the source language, so only Ukrainian has a catalog (locale/uk).

LANGUAGE_CODE = "en"
LANGUAGES = [
    ("en", "English"),
    ("uk", "Українська"),
]
LOCALE_PATHS = [BASE_DIR / "locale"]
# The language cookie outlives the session, so the choice survives logging out.
LANGUAGE_COOKIE_AGE = 365 * 24 * 60 * 60
LANGUAGE_COOKIE_SAMESITE = "Lax"
USE_I18N = True

# Timezone-aware datetimes everywhere, stored in UTC.
USE_TZ = True
TIME_ZONE = "UTC"

# Shop

# One currency for the whole shop (decision D6).
SHOP_CURRENCY = env.shop_currency

# Countries the shop delivers to (ISO 3166-1 alpha-2 codes). Customer addresses must be in
# one of them. A business setting, so it lives in code review rather than in the environment.
SHOP_SHIPPING_COUNTRIES = [
    ("UA", _("Ukraine")),
    ("PL", _("Poland")),
]

# Links in emails point here (no trailing slash).
SITE_URL = str(env.site_url).rstrip("/")

# Outgoing email. Sending happens in the request that changed the order (no task queue), so
# a slow mail server must not hold it for long.
EMAIL_HOST = env.email_host
EMAIL_PORT = env.email_port
EMAIL_HOST_USER = env.email_host_user
EMAIL_HOST_PASSWORD = env.email_host_password.get_secret_value()
EMAIL_USE_TLS = env.email_use_tls
EMAIL_TIMEOUT = 10
DEFAULT_FROM_EMAIL = env.default_from_email

# How long a checkout may hold stock while waiting for payment. A declined payment can be
# retried within this time (decision D11); afterwards the units go back on sale.
INVENTORY_RESERVATION_MINUTES = 30

# At or below this many available units a product counts as low on stock: "Only N left" in
# the shop, the admin's low stock filter and the low stock report.
SHOP_LOW_STOCK_LEVEL = 5

# Most units of one product a cart line may hold. Stops typing mistakes such as 1000 for 10.
# Also a database CHECK constraint, so changing it needs a new migration.
CART_MAX_QUANTITY = 99

# Product imports uploaded in the admin run straight away, so they are kept small. Bigger files
# go through the import_products management command, which has no row limit.
IMPORT_MAX_UPLOAD_BYTES = 5 * 1024 * 1024
IMPORT_MAX_ROWS = 20_000

# Payment gateways the shop offers (code -> class path and constructor options), built by
# infrastructure.payments.factory.get_gateway(). Only test gateways: no real provider is ever
# used and no card data is ever collected.
PAYMENT_GATEWAYS: dict[str, dict[str, Any]] = {
    "test_card": {"class": "infrastructure.payments.gateways.TestCardGateway"},
    "test_wallet": {
        "class": "infrastructure.payments.gateways.TestWalletGateway",
        "options": {"balance": Decimal("500.00")},
    },
}

# Static and media files

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]

MEDIA_URL = "media/"
MEDIA_ROOT = env.media_root

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

# Logging: everything to stdout, which is what containers expect.

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "request_id": {"()": "apps.common.log.RequestIdFilter"},
        # Masks passwords, secrets, encrypted fields and emails (checklist 6).
        "redact": {"()": "apps.common.log.RedactingFilter"},
    },
    "formatters": {
        "standard": {"format": "%(asctime)s %(levelname)s %(name)s [%(request_id)s]: %(message)s"},
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "standard",
            "filters": ["request_id", "redact"],
        },
    },
    "root": {"handlers": ["console"], "level": env.log_level},
}
