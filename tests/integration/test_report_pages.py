"""Report pages: who may see them, the date form and the CSV downloads."""

import pytest
from django.contrib.auth.models import Permission
from django.urls import reverse

pytestmark = pytest.mark.django_db

PAGES = ("reports:sales", "reports:top_products", "reports:low_stock")


def staff(client, django_user_model, *, with_permission):
    user = django_user_model.objects.create_user("staff@example.com", "x", is_staff=True)
    if with_permission:
        user.user_permissions.add(Permission.objects.get(codename="view_reports"))
    client.force_login(user)
    return user


@pytest.mark.parametrize("name", PAGES)
def test_visitors_and_customers_are_sent_to_the_admin_login(client, django_user_model, name):
    assert reverse("admin:login") in client.get(reverse(name)).url
    client.force_login(django_user_model.objects.create_user("jane@example.com", "x"))
    assert reverse("admin:login") in client.get(reverse(name)).url


@pytest.mark.parametrize("name", PAGES)
def test_staff_need_the_view_reports_permission(client, django_user_model, name):
    staff(client, django_user_model, with_permission=False)

    assert client.get(reverse(name)).status_code == 403


@pytest.mark.parametrize("name", PAGES)
def test_pages_render_for_permitted_staff(client, django_user_model, name):
    staff(client, django_user_model, with_permission=True)

    assert client.get(reverse(name)).status_code == 200


def test_sales_page_defaults_to_the_last_30_days(client, django_user_model):
    staff(client, django_user_model, with_permission=True)

    response = client.get(reverse("reports:sales"))

    assert len(response.context["rows"]) == 30


def test_invalid_range_shows_an_error(client, django_user_model):
    staff(client, django_user_model, with_permission=True)

    response = client.get(reverse("reports:sales"), {"start": "2026-02-01", "end": "2026-01-01"})

    assert "The end date is before the start date." in response.content.decode()


@pytest.mark.parametrize(
    ("name", "header"),
    [
        ("reports:sales", "day,orders,revenue,discounts"),
        ("reports:top_products", "sku,name,units,orders,revenue"),
        ("reports:low_stock", "sku,name,on_hand,reserved,available"),
    ],
)
def test_csv_downloads(client, django_user_model, name, header):
    staff(client, django_user_model, with_permission=True)

    response = client.get(
        reverse(name), {"start": "2026-01-01", "end": "2026-01-03", "format": "csv"}
    )

    assert response["Content-Type"].startswith("text/csv")
    assert response.content.decode("utf-8").startswith("\ufeff" + header)


def test_admin_header_links_to_reports_only_with_the_permission(client, django_user_model):
    user = staff(client, django_user_model, with_permission=False)
    assert reverse("reports:sales") not in client.get(reverse("admin:index")).content.decode()

    user.user_permissions.add(Permission.objects.get(codename="view_reports"))
    assert reverse("reports:sales") in client.get(reverse("admin:index")).content.decode()
