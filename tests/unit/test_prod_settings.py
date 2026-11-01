"""config.settings.prod refuses unsafe configuration at start-up.

Each case imports the production settings in a fresh Python process, because settings modules
read the environment once, at import time.
"""

import os
import subprocess
import sys

import pytest
from cryptography.fernet import Fernet
from django.conf import settings


def import_prod_settings(code="import config.settings.prod", **overrides):
    env = {
        **os.environ,
        "SECRET_KEY": "a-long-production-like-secret-key-for-this-test-only",
        "POSTGRES_PASSWORD": "test",
        "FIELD_ENCRYPTION_KEYS": Fernet.generate_key().decode(),
        "ALLOWED_HOSTS": "shop.example.com",
        "SITE_URL": "https://shop.example.com",
        **overrides,
    }
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=settings.BASE_DIR,
        env=env,
        capture_output=True,
        text=True,
    )


def test_a_public_site_url_is_accepted():
    assert import_prod_settings().returncode == 0


@pytest.mark.parametrize(
    "site_url", ["http://localhost:8000", "http://127.0.0.1", "http://[::1]:8000"]
)
def test_a_local_site_url_is_refused(site_url):
    result = import_prod_settings(SITE_URL=site_url)

    assert result.returncode != 0
    assert "SITE_URL must be the shop's public address" in result.stderr


# The SecurityMiddleware's HTTPS redirect, under the production settings, for a plain-HTTP request.
REDIRECT_CHECK = """
import django
django.setup()
from django.middleware.security import SecurityMiddleware
from django.test import RequestFactory
middleware = SecurityMiddleware(lambda request: None)
for path in ("/health/", "/products/"):
    response = middleware.process_request(RequestFactory().get(path, HTTP_HOST="shop.example.com"))
    print(path, response.status_code if response else "no redirect")
"""


def test_only_the_health_check_is_exempt_from_the_https_redirect():
    # The container's health check calls the app over plain HTTP, bypassing the proxy.
    result = import_prod_settings(
        DJANGO_SETTINGS_MODULE="config.settings.prod", code=REDIRECT_CHECK
    )

    assert result.stdout.split("\n")[:2] == ["/health/ no redirect", "/products/ 301"]


def test_djangos_deployment_check_passes():
    """``manage.py check --deploy``: Django's own review of the production security settings
    (HTTPS, HSTS, secure cookies, DEBUG, SECRET_KEY...). Any warning fails."""
    result = import_prod_settings(
        DJANGO_SETTINGS_MODULE="config.settings.prod",
        code=(
            "import django; django.setup(); from django.core.management import call_command; "
            "call_command('check', deploy=True, fail_level='WARNING')"
        ),
    )

    assert result.returncode == 0, result.stderr
