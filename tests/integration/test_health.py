from unittest import mock

import pytest
from django.db import OperationalError

pytestmark = pytest.mark.django_db


def test_health_reports_ok_when_database_is_reachable(client):
    response = client.get("/health/")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_health_reports_503_when_database_is_down(client):
    with mock.patch("apps.common.views.connection") as fake_connection:
        fake_connection.cursor.side_effect = OperationalError("connection refused")

        response = client.get("/health/")

    assert response.status_code == 503
    assert response.json() == {"status": "error", "database": "unavailable"}


def test_health_does_not_leak_error_details(client):
    with mock.patch("apps.common.views.connection") as fake_connection:
        fake_connection.cursor.side_effect = OperationalError("password authentication failed")

        response = client.get("/health/")

    assert "password" not in response.content.decode()


def test_health_is_read_only(client):
    assert client.post("/health/").status_code == 405
