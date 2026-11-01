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


def import_prod_settings(**overrides):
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
        [sys.executable, "-c", "import config.settings.prod"],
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
