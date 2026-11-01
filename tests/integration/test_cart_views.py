"""Cart pages, the add-to-cart form on product pages and the header count."""

import pytest
from django.urls import reverse

from apps.cart.models import CartItem
from apps.cart.schemas import CartLineCommand
from apps.cart.services import add_to_cart
from apps.inventory.services import receive_stock

pytestmark = pytest.mark.django_db


@pytest.fixture
def customer(django_user_model):
    return django_user_model.objects.create_user("jane@example.com", "x")


@pytest.fixture
def tea(make_product):
    product = make_product(name="Tea", price="19.99")
    receive_stock(product, 10)
    return product


def product_page(client, product):
    return client.get(reverse("catalog:product_detail", args=[product.slug])).content.decode()


def quantities(user):
    return dict(CartItem.objects.filter(cart__user=user).values_list("product_id", "quantity"))


# --- product page ------------------------------------------------------------------


def test_visitors_see_a_login_link_back_to_the_product(client, tea):
    content = product_page(client, tea)

    assert "Log in to buy" in content
    assert f"?next=/products/{tea.slug}/" in content
    assert reverse("cart:add", args=[tea.pk]) not in content


def test_customers_see_the_add_to_cart_form(client, customer, tea):
    client.force_login(customer)

    assert f'action="{reverse("cart:add", args=[tea.pk])}"' in product_page(client, tea)


def test_no_form_for_products_out_of_stock(client, customer, make_product):
    product = make_product()
    client.force_login(customer)

    content = product_page(client, product)

    assert "Out of stock" in content
    assert reverse("cart:add", args=[product.pk]) not in content


# --- adding ------------------------------------------------------------------------


def test_adding_redirects_back_with_a_message(client, customer, tea):
    client.force_login(customer)

    response = client.post(reverse("cart:add", args=[tea.pk]), {"quantity": "2"}, follow=True)

    assert response.redirect_chain[-1][0] == reverse("catalog:product_detail", args=[tea.slug])
    assert "Added to your cart." in response.content.decode()
    assert quantities(customer) == {tea.pk: 2}


def test_adding_more_than_in_stock_shows_how_many_are_left(client, customer, tea):
    client.force_login(customer)

    response = client.post(reverse("cart:add", args=[tea.pk]), {"quantity": "11"}, follow=True)

    assert "only 10 left in stock" in response.content.decode()
    assert quantities(customer) == {}


@pytest.mark.parametrize("quantity", ["0", "-1", "100", "lots"])
def test_invalid_quantities_are_rejected(client, customer, tea, quantity):
    client.force_login(customer)

    client.post(reverse("cart:add", args=[tea.pk]), {"quantity": quantity})

    assert quantities(customer) == {}


def test_visitors_posting_are_sent_to_login_then_back_to_the_product(client, tea):
    response = client.post(reverse("cart:add", args=[tea.pk]), {"quantity": "1"})

    assert response.status_code == 302
    assert response.url == f"{reverse('accounts:login')}?next=/products/{tea.slug}/"


def test_adding_needs_post(client, customer, tea):
    client.force_login(customer)

    assert client.get(reverse("cart:add", args=[tea.pk])).status_code == 405


# --- cart page -----------------------------------------------------------------------


def test_cart_page_requires_login(client):
    response = client.get(reverse("cart:detail"))

    assert response.status_code == 302
    assert response.url.startswith(reverse("accounts:login"))


def test_cart_page_shows_lines_and_subtotal(client, customer, tea):
    add_to_cart(customer, CartLineCommand(product_id=tea.pk, quantity=3))
    client.force_login(customer)

    content = client.get(reverse("cart:detail")).content.decode()

    assert '<div class="table-scroll"' in content
    assert "Tea" in content
    assert "59.97" in content


def test_update_and_remove(client, customer, tea):
    add_to_cart(customer, CartLineCommand(product_id=tea.pk, quantity=3))
    client.force_login(customer)

    client.post(reverse("cart:update", args=[tea.pk]), {"quantity": "5"})
    assert quantities(customer) == {tea.pk: 5}

    client.post(reverse("cart:update", args=[tea.pk]), {"quantity": "0"})
    assert quantities(customer) == {}

    add_to_cart(customer, CartLineCommand(product_id=tea.pk, quantity=1))
    client.post(reverse("cart:remove", args=[tea.pk]))
    assert quantities(customer) == {}


def test_customers_only_ever_change_their_own_cart(client, customer, tea, django_user_model):
    """Product ids in the URL act on the logged-in customer's cart, never anyone else's."""
    other = django_user_model.objects.create_user("bob@example.com", "x")
    add_to_cart(other, CartLineCommand(product_id=tea.pk, quantity=2))
    client.force_login(customer)

    client.post(reverse("cart:update", args=[tea.pk]), {"quantity": "9"})
    client.post(reverse("cart:remove", args=[tea.pk]))

    assert quantities(other) == {tea.pk: 2}
    assert "not in your cart" in client.get(reverse("cart:detail")).content.decode()


def test_header_shows_the_number_of_items(client, customer, tea):
    add_to_cart(customer, CartLineCommand(product_id=tea.pk, quantity=3))
    client.force_login(customer)

    assert "Cart (3)" in client.get(reverse("catalog:product_list")).content.decode()


def test_visitors_cost_no_cart_query(client, tea, django_assert_max_num_queries):
    # Same budget as before the cart existed (see test_catalog_views).
    with django_assert_max_num_queries(4):
        client.get(reverse("catalog:product_list"))


def test_cart_page_query_count_does_not_grow_with_lines(
    client, customer, make_product, django_assert_max_num_queries
):
    for number in range(8):
        product = make_product(name=f"P{number}")
        receive_stock(product, 5)
        add_to_cart(customer, CartLineCommand(product_id=product.pk, quantity=1))
    client.force_login(customer)

    # Session, user, cart lines, images, header count.
    with django_assert_max_num_queries(5):
        client.get(reverse("cart:detail"))


def test_staff_can_view_carts_read_only(client, customer, tea, django_user_model):
    add_to_cart(customer, CartLineCommand(product_id=tea.pk, quantity=1))
    client.force_login(django_user_model.objects.create_superuser("root@example.com", "x"))
    cart = customer.cart

    assert client.get(reverse("admin:cart_cart_change", args=[cart.pk])).status_code == 200
    assert client.get(reverse("admin:cart_cart_add")).status_code == 403
