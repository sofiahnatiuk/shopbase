"""RequestIdMiddleware, called directly with a stand-in view."""

import pytest
from django.http import HttpResponse
from django.test import RequestFactory

from apps.common.log import current_request_id
from apps.common.middleware import RequestIdMiddleware


def id_seen_by_the_view(request):
    """Reports the ID the view sees on the request and in the logging context."""
    return HttpResponse(f"{request.request_id} {current_request_id.get()}")


def call(**headers):
    request = RequestFactory().get("/", headers=headers)
    return RequestIdMiddleware(id_seen_by_the_view)(request)


def test_a_new_id_is_made_and_returned():
    response = call()

    request_id = response["X-Request-ID"]
    assert len(request_id) == 32
    assert response.content.decode() == f"{request_id} {request_id}"


def test_every_request_gets_its_own_id():
    assert call()["X-Request-ID"] != call()["X-Request-ID"]


def test_a_safe_incoming_id_is_reused():
    response = call(x_request_id="proxy-7f3a.42")

    assert response["X-Request-ID"] == "proxy-7f3a.42"
    assert response.content.decode() == "proxy-7f3a.42 proxy-7f3a.42"


@pytest.mark.parametrize(
    "unsafe",
    ["has space", "line\nbreak", "x" * 65, "<script>", ""],
    ids=["space", "newline", "too-long", "markup", "empty"],
)
def test_an_unsafe_incoming_id_is_replaced(unsafe):
    response = call(x_request_id=unsafe)

    assert response["X-Request-ID"] != unsafe
    assert len(response["X-Request-ID"]) == 32


def test_the_logging_context_is_cleared_after_the_request():
    call(x_request_id="done-1")

    assert current_request_id.get() == "-"


def test_the_logging_context_is_cleared_when_the_view_raises():
    def broken(request):
        raise RuntimeError

    with pytest.raises(RuntimeError):
        RequestIdMiddleware(broken)(RequestFactory().get("/"))

    assert current_request_id.get() == "-"
