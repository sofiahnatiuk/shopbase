"""Fixtures for the whole suite."""

import pytest
from django.utils import translation


@pytest.fixture(autouse=True)
def reset_language():
    """Requests made with the test client run in this thread, and LocaleMiddleware leaves
    the request's language active afterwards. Reset it, so one test's language never
    leaks into the next."""
    yield
    translation.deactivate()
