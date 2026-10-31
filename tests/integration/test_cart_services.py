"""Cart services and the cart summary."""

from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction

from apps.cart.exceptions import (
    CartItemNotFoundError,
    CartLimitError,
    NotEnoughStockError,
    ProductUnavailableError,
)
from apps.cart.models import Cart, CartItem
from apps.cart.schemas import CartLineCommand
from apps.cart.selectors import LineProblem, cart_item_count, get_cart_summary
from apps.cart.services import add_to_cart, clear_cart, remove_from_cart, set_quantity
from apps.catalog.models import Product
from apps.inventory.services import receive_stock, reserve

pytestmark = pytest.mark.django_db


@pytest.fixture
def customer(django_user_model):
    return django_user_model.objects.create_user("jane@example.com", "x")


@pytest.fixture
def tea(make_product):
    product = make_product(name="Tea", price="19.99")
    receive_stock(product, 10)
    return product


def line(product_id, quantity):
    return CartLineCommand(product_id=product_id, quantity=quantity)


def quantities(user):
    return dict(CartItem.objects.filter(cart__user=user).values_list("product_id", "quantity"))


# --- adding ------------------------------------------------------------------------


def test_first_add_creates_the_cart_and_remembers_the_price(customer, tea):
    item = add_to_cart(customer, line(tea.pk, 2))

    assert Cart.objects.filter(user=customer).count() == 1
    assert (item.quantity, item.price_when_added) == (2, Decimal("19.99"))


def test_adding_again_adds_to_the_same_line(customer, tea):
    add_to_cart(customer, line(tea.pk, 2))
    add_to_cart(customer, line(tea.pk, 3))

    assert quantities(customer) == {tea.pk: 5}


def test_cannot_add_more_than_is_available(customer, tea):
    reserve({tea.pk: 7})  # someone else is checking out 7 of the 10
    add_to_cart(customer, line(tea.pk, 2))

    with pytest.raises(NotEnoughStockError) as error:
        add_to_cart(customer, line(tea.pk, 2))

    assert error.value.available == 3
    assert quantities(customer) == {tea.pk: 2}


def test_never_stocked_products_cannot_be_added(customer, make_product):
    with pytest.raises(NotEnoughStockError) as error:
        add_to_cart(customer, line(make_product().pk, 1))

    assert error.value.available == 0


@pytest.mark.parametrize("state", ["inactive", "missing"])
def test_unavailable_products_cannot_be_added(customer, tea, state):
    product_id = tea.pk
    if state == "inactive":
        Product.objects.filter(pk=tea.pk).update(is_active=False)
    else:
        product_id = 999_999

    with pytest.raises(ProductUnavailableError):
        add_to_cart(customer, line(product_id, 1))


def test_a_line_is_capped_at_the_cart_limit(customer, make_product, settings):
    product = make_product()
    receive_stock(product, 500)
    add_to_cart(customer, line(product.pk, settings.CART_MAX_QUANTITY))

    with pytest.raises(CartLimitError):
        add_to_cart(customer, line(product.pk, 1))


# --- changing and removing -----------------------------------------------------------


def test_set_quantity_changes_or_removes_a_line(customer, tea):
    add_to_cart(customer, line(tea.pk, 2))

    set_quantity(customer, line(tea.pk, 6))
    assert quantities(customer) == {tea.pk: 6}

    assert set_quantity(customer, line(tea.pk, 0)) is None
    assert quantities(customer) == {}


def test_increasing_is_checked_against_stock(customer, tea):
    add_to_cart(customer, line(tea.pk, 2))

    with pytest.raises(NotEnoughStockError):
        set_quantity(customer, line(tea.pk, 11))


def test_reducing_is_always_allowed_even_when_sold_out_or_withdrawn(customer, tea):
    add_to_cart(customer, line(tea.pk, 5))
    reserve({tea.pk: 10})  # sold out meanwhile
    Product.objects.filter(pk=tea.pk).update(is_active=False)

    set_quantity(customer, line(tea.pk, 1))

    assert quantities(customer) == {tea.pk: 1}


def test_changing_a_product_not_in_the_cart_is_reported(customer, tea):
    with pytest.raises(CartItemNotFoundError):
        set_quantity(customer, line(tea.pk, 1))


def test_remove_and_clear(customer, tea, make_product):
    mug = make_product(name="Mug")
    receive_stock(mug, 5)
    add_to_cart(customer, line(tea.pk, 1))
    add_to_cart(customer, line(mug.pk, 1))

    remove_from_cart(customer, tea.pk)
    assert quantities(customer) == {mug.pk: 1}

    clear_cart(customer)
    assert quantities(customer) == {}


# --- database rules ---------------------------------------------------------------


@pytest.mark.parametrize("quantity", [0, 100])
def test_database_rejects_quantities_outside_the_range(customer, tea, quantity):
    cart = Cart.objects.create(user=customer)

    with pytest.raises(IntegrityError), transaction.atomic():
        CartItem.objects.create(cart=cart, product=tea, quantity=quantity, price_when_added=1)


def test_database_allows_one_line_per_product(customer, tea):
    cart = Cart.objects.create(user=customer)
    CartItem.objects.create(cart=cart, product=tea, quantity=1, price_when_added=1)

    with pytest.raises(IntegrityError), transaction.atomic():
        CartItem.objects.create(cart=cart, product=tea, quantity=1, price_when_added=1)


# --- summary -----------------------------------------------------------------------


def test_summary_uses_current_prices_and_exact_decimal_totals(customer, tea, make_product):
    mug = make_product(name="Mug", price="0.10")
    receive_stock(mug, 5)
    add_to_cart(customer, line(tea.pk, 3))
    add_to_cart(customer, line(mug.pk, 3))

    summary = get_cart_summary(customer)

    assert [(ln.product.name, ln.line_total) for ln in summary.lines] == [
        ("Tea", Decimal("59.97")),
        ("Mug", Decimal("0.30")),  # 3 x 0.10 is exactly 0.30, unlike with floats
    ]
    assert summary.subtotal == Decimal("60.27")
    assert summary.item_count == 6
    assert summary.can_checkout


def test_summary_flags_problems_and_price_changes(customer, tea, make_product):
    gone = make_product(name="Gone")
    receive_stock(gone, 5)
    sold_out = make_product(name="Sold out")
    receive_stock(sold_out, 5)
    for product in (tea, gone, sold_out):
        add_to_cart(customer, line(product.pk, 4))
    Product.objects.filter(pk=gone.pk).update(is_active=False)
    reserve({sold_out.pk: 5})
    reserve({tea.pk: 8})  # 2 of the 4 in the cart remain
    Product.objects.filter(pk=tea.pk).update(price=Decimal("21.50"))

    lines = {ln.product.name: ln for ln in get_cart_summary(customer).lines}

    assert lines["Gone"].problem is LineProblem.UNAVAILABLE
    assert lines["Sold out"].problem is LineProblem.OUT_OF_STOCK
    assert (lines["Tea"].problem, lines["Tea"].available) == (LineProblem.NOT_ENOUGH_STOCK, 2)
    assert lines["Tea"].price_changed
    assert (lines["Tea"].previous_price, lines["Tea"].unit_price) == (
        Decimal("19.99"),
        Decimal("21.50"),
    )
    assert not get_cart_summary(customer).can_checkout


def test_empty_cart_cannot_check_out(customer):
    summary = get_cart_summary(customer)

    assert (summary.lines, summary.subtotal, summary.can_checkout) == ([], Decimal("0.00"), False)


def test_summary_costs_two_queries_however_many_lines(
    customer, make_product, django_assert_num_queries
):
    for number in range(6):
        product = make_product(name=f"P{number}")
        receive_stock(product, 5)
        add_to_cart(customer, line(product.pk, 1))

    with django_assert_num_queries(2):
        summary = get_cart_summary(customer)
        [(ln.product.category.name, ln.product.main_image, ln.available) for ln in summary.lines]


def test_item_count_is_one_query(customer, tea, django_assert_num_queries):
    add_to_cart(customer, line(tea.pk, 3))

    with django_assert_num_queries(1):
        assert cart_item_count(customer) == 3
