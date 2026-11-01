"""Which language pages are shown in, the language switcher, and translated output."""

from decimal import Decimal

import pytest
from django.conf import settings
from django.template import Context, Template
from django.urls import reverse
from django.utils import translation

from apps.accounts.services import ensure_profile
from apps.common.money import format_money
from apps.orders.exceptions import EmptyCartError, OrderNotFulfillableError
from apps.orders.services import place_order

from .orders_helpers import checkout, fill_cart, give_address, stock

pytestmark = pytest.mark.django_db

PASSWORD = "Correct-horse-battery-1"
COOKIE = settings.LANGUAGE_COOKIE_NAME
PRODUCTS = reverse("catalog:product_list")


@pytest.fixture
def customer(django_user_model):
    return django_user_model.objects.create_user("jane@example.com", PASSWORD)


def heading_language(response):
    content = response.content.decode()
    assert response.status_code == 200
    return "uk" if "Товари" in content else "en" if "Products" in content else None


# --- choosing the language -------------------------------------------------------


def test_english_is_the_default(client):
    response = client.get(PRODUCTS)

    assert heading_language(response) == "en"
    assert '<html lang="en">' in response.content.decode()


def test_the_browser_language_is_used(client):
    response = client.get(PRODUCTS, headers={"accept-language": "uk,en;q=0.5"})

    assert heading_language(response) == "uk"
    assert '<html lang="uk">' in response.content.decode()
    assert response["Content-Language"] == "uk"


def test_the_language_cookie_beats_the_browser_language(client):
    client.cookies[COOKIE] = "en"

    response = client.get(PRODUCTS, headers={"accept-language": "uk"})

    assert heading_language(response) == "en"


def test_login_switches_to_the_profile_language(client, customer):
    profile = ensure_profile(customer)
    profile.language = "uk"
    profile.save()

    response = client.post(
        reverse("accounts:login"), {"username": "jane@example.com", "password": PASSWORD}
    )

    assert response.cookies[COOKIE].value == "uk"
    assert heading_language(client.get(PRODUCTS)) == "uk"


def test_saving_the_profile_switches_the_language_and_says_so_in_it(client, customer):
    client.force_login(customer)

    response = client.post(
        reverse("accounts:profile"),
        {"phone": "", "language": "uk", "timezone": "Europe/Kyiv"},
        follow=True,
    )

    assert client.cookies[COOKIE].value == "uk"
    assert "Профіль збережено." in response.content.decode()


def test_registration_keeps_the_language_the_visitor_browsed_in(client, django_user_model):
    client.post(
        reverse("accounts:register"),
        {"email": "new@example.com", "password1": PASSWORD, "password2": PASSWORD},
        headers={"accept-language": "uk"},
    )

    user = django_user_model.objects.get(email="new@example.com")
    assert user.profile.language == "uk"
    assert client.cookies[COOKIE].value == "uk"


# --- the language switcher -------------------------------------------------------

SWITCH = reverse("accounts:set_language")


def test_switcher_sets_the_cookie_and_goes_back(client):
    response = client.post(SWITCH, {"language": "uk", "next": f"{PRODUCTS}?q=tea"})

    assert response.status_code == 302
    assert response.url == f"{PRODUCTS}?q=tea"
    assert response.cookies[COOKIE].value == "uk"
    assert response.cookies[COOKIE]["samesite"] == "Lax"
    assert heading_language(client.get(PRODUCTS)) == "uk"


def test_switcher_saves_a_customers_choice_in_the_profile(client, customer):
    client.force_login(customer)

    client.post(SWITCH, {"language": "uk", "next": PRODUCTS})

    assert ensure_profile(customer).language == "uk"


def test_switcher_refuses_unknown_languages(client):
    response = client.post(SWITCH, {"language": "de", "next": PRODUCTS})

    assert response.status_code == 400
    assert COOKIE not in response.cookies


@pytest.mark.parametrize("target", ["https://evil.example/", "//evil.example/", ""])
def test_switcher_only_goes_back_to_this_site(client, target):
    response = client.post(SWITCH, {"language": "en", "next": target})

    assert response.url == "/"


def test_switcher_accepts_post_only(client):
    assert client.get(SWITCH, {"language": "uk"}).status_code == 405


def test_every_page_has_the_switcher_with_the_current_language_marked(client):
    content = client.get(PRODUCTS, headers={"accept-language": "uk"}).content.decode()

    assert f'action="{SWITCH}"' in content
    assert 'value="uk" lang="uk"' in content
    assert 'aria-pressed="true">Українська' in content
    assert ">English</button>" in content  # each language named in itself, never translated


# --- translated output -----------------------------------------------------------


@pytest.mark.parametrize(
    ("count", "expected"),
    [(1, "1 товар"), (3, "3 товари"), (5, "5 товарів"), (11, "11 товарів"), (21, "21 товар")],
)
def test_ukrainian_plural_forms(count, expected):
    template = Template(
        "{% load i18n %}{% blocktranslate count counter=n %}{{ counter }} product found"
        "{% plural %}{{ counter }} products found{% endblocktranslate %}"
    )

    with translation.override("uk"):
        assert template.render(Context({"n": count})) == f"Знайдено {expected}"


def test_money_follows_the_language():
    amount = Decimal("1612.65")

    assert format_money(amount) == "1,612.65 USD"
    with translation.override("uk"):
        assert format_money(amount) == "1\xa0612,65 USD"


def test_service_errors_are_shown_in_the_active_language(customer):
    with pytest.raises(EmptyCartError) as error:
        place_order(customer, checkout(give_address(customer)))

    with translation.override("uk"):
        assert str(error.value) == "Ваш кошик порожній."
        assert "“Оплачено”" in str(OrderNotFulfillableError("paid"))
    assert str(error.value) == "Your cart is empty."


def test_status_reasons_are_translated_on_the_order_page(client, customer, make_product):
    fill_cart(customer, (stock(make_product(), 5), 1))
    order = place_order(customer, checkout(give_address(customer)))
    client.force_login(customer)
    client.cookies[COOKIE] = "uk"

    content = client.get(reverse("orders:detail", args=[order.number])).content.decode()

    assert "Замовлення оформлено" in content  # stored as "Order placed"
    assert order.history.get().reason == "Order placed"
