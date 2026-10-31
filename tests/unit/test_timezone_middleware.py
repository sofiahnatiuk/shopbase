"""TimezoneMiddleware, called directly with a plain dict standing in for the session."""

import pytest
from django.http import HttpResponse
from django.test import RequestFactory
from django.utils import timezone

from apps.common.middleware import TIMEZONE_SESSION_KEY, TimezoneMiddleware


def active_timezone_name(request):
    """A stand-in view that reports which timezone the middleware activated."""
    return HttpResponse(timezone.get_current_timezone_name())


def call(session):
    request = RequestFactory().get("/")
    request.session = session
    return TimezoneMiddleware(active_timezone_name)(request).content.decode()


@pytest.fixture(autouse=True)
def reset_timezone():
    yield
    timezone.deactivate()


def test_timezone_from_the_session_is_activated():
    assert call({TIMEZONE_SESSION_KEY: "Europe/Kyiv"}) == "Europe/Kyiv"


def test_without_a_session_value_the_default_utc_is_used():
    timezone.activate("Asia/Tokyo")  # left over from a previous request on this thread

    assert call({}) == "UTC"


@pytest.mark.parametrize("bad_name", ["Mars/Olympus_Mons", "../../etc/passwd"])
def test_unknown_timezone_falls_back_to_utc_and_is_forgotten(bad_name):
    session = {TIMEZONE_SESSION_KEY: bad_name}

    assert call(session) == "UTC"
    assert TIMEZONE_SESSION_KEY not in session


@pytest.mark.django_db
def test_middleware_makes_no_database_queries(django_assert_num_queries):
    with django_assert_num_queries(0):
        call({TIMEZONE_SESSION_KEY: "Europe/Kyiv"})
