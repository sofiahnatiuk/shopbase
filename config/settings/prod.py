"""Production settings. Fails fast on unsafe configuration."""

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403
from .base import ALLOWED_HOSTS, SECRET_KEY, env

if SECRET_KEY.startswith("django-insecure"):
    raise ImproperlyConfigured("SECRET_KEY must not be a Django development key.")
if not ALLOWED_HOSTS:
    raise ImproperlyConfigured("ALLOWED_HOSTS must be set in production.")
if env.site_url.host in {"localhost", "127.0.0.1", "[::1]", "::1"}:
    # Customers would get emails with links to their own computer.
    raise ImproperlyConfigured("SITE_URL must be the shop's public address in production.")

DEBUG = False

# Sensitive data in transit and in cookies (competency 6).
SECURE_SSL_REDIRECT = env.secure_ssl_redirect
# The container's health check calls the app directly over HTTP, not through the proxy; a
# redirect to HTTPS would make it fail. The page shows only whether the database answers.
SECURE_REDIRECT_EXEMPT = [r"^health/$"]
SECURE_HSTS_SECONDS = 31_536_000 if env.secure_ssl_redirect else 0
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
LANGUAGE_COOKIE_SECURE = True

# Only trust X-Forwarded-Proto when a reverse proxy we control sets it;
# otherwise clients could spoof HTTPS.
if env.trust_forwarded_proto:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Hashed, compressed static files (needs `collectstatic`, done in the image build).
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
