"""Stock status on the storefront pages."""

import pytest
from django.urls import reverse

from apps.inventory.services import receive_stock, reserve

pytestmark = pytest.mark.django_db


def detail(client, product):
    return client.get(reverse("catalog:product_detail", args=[product.slug])).content.decode()


@pytest.mark.parametrize(
    ("units", "reserved", "expected"),
    [(0, 0, "Out of stock"), (4, 4, "Out of stock"), (8, 4, "Only 4 left"), (20, 0, "In stock")],
)
def test_product_page_shows_the_available_stock(client, make_product, units, reserved, expected):
    product = make_product()
    if units:
        receive_stock(product, units)
    if reserved:
        reserve({product.pk: reserved})

    assert expected in detail(client, product)


def test_cards_only_flag_products_that_are_out_of_stock(client, make_product):
    receive_stock(make_product(name="Plenty"), 20)
    receive_stock(make_product(name="Few"), 2)
    make_product(name="Never stocked")

    content = client.get(reverse("catalog:product_list")).content.decode()

    assert content.count("Out of stock") == 1
    assert "Only 2 left" not in content  # the low-stock wording is for the product page


def test_stock_does_not_add_queries_to_the_product_list(
    client, make_product, django_assert_max_num_queries
):
    for number in range(10):
        receive_stock(make_product(name=f"Tea {number}"), number + 1)

    # Same budget as without stock (see test_catalog_views): the stock row is joined.
    with django_assert_max_num_queries(4):
        client.get(reverse("catalog:product_list"))
