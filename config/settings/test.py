"""Settings used by pytest.

Tests run against PostgreSQL (connection details come from the environment or
``.env``), because transactions and row-level locking are part of what we test.
"""

import os

from cryptography.fernet import Fernet

# A throw-away key so tests do not need SECRET_KEY configured. Set before the
# base module reads the environment.
os.environ.setdefault("SECRET_KEY", "test-only-secret-key-never-used-outside-the-test-suite")
# A fresh encryption key per test run: the test database is recreated each run, so
# nothing encrypted with an earlier key needs to be read back. No key is committed.
os.environ.setdefault("FIELD_ENCRYPTION_KEYS", Fernet.generate_key().decode())

from .base import *  # noqa: E402, F403

DEBUG = False

# A fast hasher keeps the suite quick; tests that care about Argon2 switch back
# to base.PASSWORD_HASHERS explicitly.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

# Uploaded files are kept in memory, so tests never write to disk or leave files behind.
STORAGES = {
    **STORAGES,  # noqa: F405
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
}
