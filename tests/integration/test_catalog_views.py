"""Storefront pages and the product admin."""

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from apps.catalog.models import Product
from apps.catalog.views import PRODUCTS_PER_PAGE

pytestmark = pytest.mark.django_db


def list_url():
    return reverse("catalog:product_list")


def page_names(response):
    return [product.name for product in response.context["page"]]


def test_list_is_public_and_shows_active_products(client, make_product):
    make_product(name="Green tea", price="12.50")
    make_product(name="Hidden", is_active=False)

    response = client.get(list_url())

    assert response.status_code == 200
    assert page_names(response) == ["Green tea"]
    assert "12.50" in response.content.decode()


def test_filters_come_from_the_query_string(client, make_category, make_product):
    tea = make_category("Tea")
    make_product(name="Green tea", category=tea, price="10.00")
    make_product(name="Black tea", category=tea, price="30.00")
    make_product(name="Mug", price="10.00")

    response = client.get(list_url(), {"category": tea.slug, "max_price": "20", "q": "tea"})

    assert page_names(response) == ["Green tea"]


def test_invalid_filters_show_errors_and_no_results(client, make_product):
    make_product()

    response = client.get(list_url(), {"min_price": "abc", "category": "no-such-category"})

    assert response.status_code == 200
    assert set(response.context["form"].errors) == {"min_price", "category"}
    assert page_names(response) == []


def test_reversed_price_range_is_reported(client, make_product):
    response = client.get(list_url(), {"min_price": "20", "max_price": "10"})

    assert "max_price" in response.context["form"].errors


def test_pagination_keeps_the_filters_in_page_links(client, make_product):
    for number in range(PRODUCTS_PER_PAGE + 1):
        make_product(name=f"Tea {number:02}")

    response = client.get(list_url(), {"q": "tea", "sort": "name"})

    assert len(page_names(response)) == PRODUCTS_PER_PAGE
    assert "?q=tea&amp;sort=name&amp;page=2" in response.content.decode()
    second = client.get(list_url(), {"q": "tea", "sort": "name", "page": "2"})
    assert page_names(second) == [f"Tea {PRODUCTS_PER_PAGE:02}"]


@pytest.mark.parametrize("page", ["99", "abc", "-1"])
def test_out_of_range_pages_do_not_fail(client, make_product, page):
    make_product()

    assert client.get(list_url(), {"page": page}).status_code == 200


def test_list_query_count_does_not_grow_with_products(
    client, make_category, make_product, django_assert_max_num_queries
):
    tea = make_category("Tea")
    for number in range(PRODUCTS_PER_PAGE):
        make_product(name=f"Tea {number}", category=tea)

    # Session/auth (anonymous: none), category choices, count, page of products, images.
    with django_assert_max_num_queries(4):
        client.get(list_url())


def test_detail_page_shows_the_product_and_breadcrumbs(client, make_category, make_product):
    drinks = make_category("Drinks")
    tea = make_category("Tea", parent=drinks)
    product = make_product(name="Зелений чай", category=tea, price="99.90")

    response = client.get(reverse("catalog:product_detail", args=[product.slug]))

    content = response.content.decode()
    assert response.status_code == 200
    assert "Зелений чай" in content
    assert "99.90" in content
    assert [category.name for category in response.context["breadcrumbs"]] == ["Drinks", "Tea"]


def test_inactive_and_unknown_products_are_not_found(client, make_product):
    hidden = make_product(name="Hidden", is_active=False)

    assert client.get(reverse("catalog:product_detail", args=[hidden.slug])).status_code == 404
    assert client.get(reverse("catalog:product_detail", args=["nope"])).status_code == 404


# --- admin -----------------------------------------------------------------------


@pytest.fixture
def staff_client(client):
    admin = get_user_model().objects.create_superuser("root@example.com", "Tr1cky-passw0rd-xyz")
    client.force_login(admin)
    return client


def test_products_cannot_be_deleted_in_the_admin(staff_client, make_product):
    product = make_product()

    response = staff_client.post(reverse("admin:catalog_product_delete", args=[product.pk]))

    assert response.status_code == 403
    assert Product.objects.filter(pk=product.pk).exists()


def test_deactivate_action(staff_client, make_product):
    product = make_product()

    staff_client.post(
        reverse("admin:catalog_product_changelist"),
        {"action": "deactivate", "_selected_action": [product.pk]},
    )

    assert Product.objects.get(pk=product.pk).is_active is False


def test_admin_pages_render(staff_client, make_product):
    product = make_product()

    for url in (
        reverse("admin:catalog_product_changelist"),
        reverse("admin:catalog_product_change", args=[product.pk]),
        reverse("admin:catalog_category_changelist"),
    ):
        assert staff_client.get(url).status_code == 200
