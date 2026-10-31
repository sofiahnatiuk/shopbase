"""Local development settings."""

from .base import *  # noqa: F403
from .base import ALLOWED_HOSTS as _ALLOWED_HOSTS

DEBUG = True

# Fall back to the usual local names when ALLOWED_HOSTS is not set.
ALLOWED_HOSTS = _ALLOWED_HOSTS or ["localhost", "127.0.0.1", "[::1]"]

# Emails are printed to the console instead of being sent.
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
